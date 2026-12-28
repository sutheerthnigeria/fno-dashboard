"""Build a private, read-only research index from staged snapshots.

Annual values and actions lack publication timestamps and must not be used
for point-in-time backtests. Rebuilds leave the old database intact on failure.
"""
import argparse
import csv
import gzip
import json
import os
import sqlite3
from pathlib import Path


def build(root):
    os.umask(0o077)
    target = root/"research-reference.sqlite"
    temp = root/"research-reference.build.sqlite"
    if temp.exists():
        raise RuntimeError("Build file exists. Inspect it before retrying.")
    actions = root/"corporate-actions"
    annual = root/"annual-financials-exploratory"
    a = json.loads((actions/"current.json").read_text())
    f = json.loads((annual/"current.json").read_text())
    s = json.loads((root/"symbol-history/current.json").read_text())
    con = sqlite3.connect(temp)
    try:
        con.executescript("""
        CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE renames (old TEXT, new TEXT, effective TEXT);
        CREATE TABLE actions (symbol TEXT, company TEXT, series TEXT, purpose TEXT,
          ex_date TEXT, record_date TEXT, published_at TEXT);
        CREATE TABLE annual (symbol TEXT, basis TEXT, fy_end_year TEXT, field TEXT,
          value_as_printed TEXT, scale_outlier TEXT);
        """)
        with con:
            for name, record in (("actions",a),("annual",f),("renames",{k:v for k,v in s.items() if k!="changes"})):
                con.execute("INSERT INTO metadata VALUES (?,?)",(name,json.dumps(record)))
            con.executemany("INSERT INTO renames VALUES (?,?,?)",s["changes"])
            with gzip.open(actions/(a["git_blob"]+".jsonl.gz"),"rt",encoding="utf8") as stream:
                def records():
                    for line in stream:
                        r=json.loads(line)
                        yield tuple(r.get(k) for k in ("symbol","company","series","purpose","ex_date","record_date","published_at"))
                con.executemany("INSERT INTO actions VALUES (?,?,?,?,?,?,?)",records())
            with gzip.open(annual/(f["git_blob"]+".csv.gz"),"rt",encoding="utf8",newline="") as stream:
                reader=csv.DictReader(stream)
                con.executemany("INSERT INTO annual VALUES (?,?,?,?,?,?)",
                    ((r["symbol"],r["basis"],r["fy_end_year"],r["field"],
                      r["value_crore_or_as_printed"],r["flagged_scale_outlier"]) for r in reader))
            con.executescript("""
            CREATE INDEX actions_symbol ON actions(symbol,ex_date);
            CREATE INDEX annual_symbol ON annual(symbol,fy_end_year);
            CREATE INDEX renames_new ON renames(new,effective);
            """)
        counts = {name:con.execute("SELECT count(*) FROM "+name).fetchone()[0]
                  for name in ("actions","annual","renames")}
        if counts["actions"]!=a["rows"] or counts["annual"]!=f["counts"]["rows"] or counts["renames"]!=s["valid"]:
            raise ValueError("Snapshot row count mismatch")
        con.close()
        temp.replace(target)
        return counts
    except BaseException:
        con.close()
        raise


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    print(json.dumps(build(parser.parse_args().root)))

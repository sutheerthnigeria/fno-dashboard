"""Read-only lookup of private reference data. Annual values are exploratory."""
import argparse
import json
import sqlite3
from pathlib import Path


def lookup(root, symbol):
    db = (root/"research-reference.sqlite").resolve()
    con = sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)
    con.row_factory = sqlite3.Row
    symbol = symbol.strip().upper()
    try:
        def rows(sql):
            return [dict(row) for row in con.execute(sql,(symbol,))]
        return dict(symbol=symbol,
            warning="Annual values and actions lack publication times. Exploratory use only.",
            renames=rows("SELECT * FROM renames WHERE old=?1 OR new=?1 ORDER BY effective"),
            actions=rows("SELECT * FROM actions WHERE symbol=? ORDER BY ex_date DESC LIMIT 20"),
            annual=rows("SELECT * FROM annual WHERE symbol=? ORDER BY fy_end_year DESC LIMIT 100"))
    finally:
        con.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("symbol")
    args=parser.parse_args()
    print(json.dumps(lookup(args.root,args.symbol),indent=2))

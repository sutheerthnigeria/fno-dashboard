"""Compacts the research/ outputs (pipeline/backtest.py's options-strategy backtests and
pipeline/indicator_backtest.py's EMA/SMA/RSI/52-week sweep) into site/data/research.json.

Why this exists: GitHub Pages only serves the site/ directory (see daily.yml's
upload-pages-artifact path: site) -- the research/ folder itself is never deployed, so
without this step none of those results are reachable from the live website at all, only
from the repo. Run after pipeline/backtest.py and/or pipeline/indicator_backtest.py.
"""
import csv
import json

from config import ROOT, SITE_DATA

RESEARCH = ROOT / "research"
OUT = SITE_DATA / "research.json"


def _num(v):
    try:
        f = float(v)
        return int(f) if f.is_integer() and "." not in str(v) else f
    except (TypeError, ValueError):
        return v


def _rows(name: str) -> list[dict]:
    path = RESEARCH / name
    if not path.exists():
        return []
    with path.open() as f:
        return [{k: _num(v) for k, v in r.items()} for r in csv.DictReader(f)]


def _json(name: str):
    path = RESEARCH / name
    return json.loads(path.read_text()) if path.exists() else None


def main():
    out = {
        "options": _json("backtest_summary.json"),
        "indicator_summary": _json("indicator_backtest_summary.json"),
        "ma_sweep": _rows("indicator_backtest_ma_sweep.csv"),
        "high_low_52w": _rows("indicator_backtest_52w.csv"),
        "rsi": _rows("indicator_backtest_rsi.csv"),
    }
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, separators=(",", ":")))
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()

"""Weekly EOD research signal classification and accumulation."""
import argparse
import datetime as dt
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def number(row, key):
    v = row.get(key)
    return v if isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v) else None


def classify(r):
    """Return independently named research triggers. Missing inputs never pass."""
    close = number(r, "close")
    liquidity = number(r, "turnover_cr")
    if close is None or close <= 0 or liquidity is None or liquidity < 1:
        return {"swing": [], "invest": []}
    high = number(r, "dist_hi52")
    vol = number(r, "vol_mult")
    rs = number(r, "rs_1m")
    rsi = number(r, "rsi")
    cagr = number(r, "cagr_3y_pct")
    swing, invest = [], []
    if high is not None and high >= -3 and vol is not None and vol >= 1.5 and rs is not None and rs > 0:
        swing.append("Near 52W high + volume + relative strength")
    if r.get("above_sma50") is True and r.get("above_sma200") is True and rs is not None and rs > 2 and rsi is not None and 50 <= rsi <= 70:
        swing.append("Trend continuation")
    if r.get("above_sma200") is True and rsi is not None and 40 <= rsi <= 50 and rs is not None and rs > 0:
        swing.append("Pullback watch")
    if r.get("above_sma200") is True and high is not None and high >= -20 and (cagr is None or cagr >= 12):
        invest.append("Long-term price strength")
    fin = r.get("fundamentals") or {}
    roce, debt, growth, pe = (number(fin, k) for k in ("roce_pct", "debt_equity", "revenue_cagr_3y_pct", "pe"))
    if all(v is not None for v in (roce, debt, growth, pe)) and roce >= 15 and 0 <= debt <= 1 and growth >= 10 and pe > 0:
        invest.append("Financial quality screen")
    return {"swing": swing, "invest": invest}


def update(state, rows, date):
    day = dt.date.fromisoformat(date)
    monday = (day - dt.timedelta(days=day.weekday())).isoformat()
    weeks = state.setdefault("weeks", {})
    week = weeks.setdefault(monday, {"swing": {}, "invest": {}})
    for row in rows:
        sym = row.get("sym")
        if not isinstance(sym, str) or not sym:
            continue
        for category, reasons in classify(row).items():
            if not reasons:
                continue
            entry = week[category].setdefault(sym, {"first_seen": date, "last_seen": date, "events": {}})
            entry["first_seen"] = min(entry["first_seen"], date)
            entry["last_seen"] = max(entry["last_seen"], date)
            entry["events"][date] = reasons
            if date >= entry.get("snapshot_date", ""):
                entry["snapshot_date"] = date
                entry["snapshot"] = {k: row.get(k) for k in (
                    "name", "sector", "close", "vol_mult", "rs_1m", "rsi", "dist_hi52", "cagr_3y_pct", "turnover_cr", "in_fno", "fundamentals")}
    state["as_of"] = max(state.get("as_of", ""), date)
    state["weeks"] = dict(sorted(weeks.items(), reverse=True)[:12])
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=ROOT / "site" / "data")
    args = parser.parse_args()
    folder = args.data_dir
    market = json.loads((folder / "market.json").read_text(encoding="utf-8"))
    if market.get("demo") or market.get("source") != "nse":
        raise SystemExit("Weekly discovery requires real NSE data")
    rows = json.loads((folder / "latest.json").read_text(encoding="utf-8"))
    if not rows:
        raise SystemExit("Empty stock universe")
    target = folder / "weekly.json"
    state = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {"version": 1}
    state = update(state, rows, market["date"])
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(state, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    temp.replace(target)


if __name__ == "__main__":
    main()

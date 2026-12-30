"""Pull intraday quotes for the current F&O universe from Angel One SmartAPI
and write site/data/live.json, so the dashboard shows movement *during* market
hours -- the rest of the pipeline (fetch_nse.py / build.py) only updates after
NSE publishes its end-of-day bhavcopy files, once the market has closed.

Run on a tighter schedule than the daily pipeline (see
.github/workflows/live.yml), e.g. every 10-15 minutes, 09:15-15:30 IST.

Usage: python pipeline/fetch_live.py
"""
import json
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timezone

from config import SITE_DATA
from smartapi_auth import load_scrip_master, login, resolve_token

RATE_LIMIT_SLEEP = 1.1  # SmartAPI quote endpoint: ~10 req/s; we batch per call, so one pause is enough


def load_universe() -> list:
    """F&O symbols the dashboard already knows about, from the latest EOD build."""
    latest_path = SITE_DATA / "latest.json"
    if not latest_path.exists():
        sys.exit(f"{latest_path} not found -- run pipeline/build.py at least once first.")
    with open(latest_path) as f:
        latest = json.load(f)
    return [row["sym"] for row in latest if row.get("sym")]


def check_history_after_quotes(client, quotes):
    """Manual diagnostic only. Never replace the live job's result with an API error."""
    if os.getenv("CHECK_ANGEL_HISTORY") != "true":
        return
    if not quotes:
        print("::warning::Historical comparison skipped because no live quotes were returned")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))
    try:
        from check_angel import check_history
        result = check_history(client)
        print("Angel same-session history:", result)
    except (Exception, SystemExit):
        print("::warning::Historical comparison failed after the quote snapshot")
    finally:
        sys.path.pop(0)


def main():
    symbols = load_universe()
    print(f"Fetching live quotes for {len(symbols)} F&O stocks...")

    scrips = load_scrip_master()
    token_map = {}  # token -> sym
    tokens = []
    for sym in symbols:
        token = resolve_token(scrips, "NSE", f"{sym}-EQ")
        if token is None:
            print(f"WARNING: no NSE token for {sym} -- skipping")
            continue
        token_map[token] = sym
        tokens.append(token)

    if not tokens:
        sys.exit("No symbols resolved to tokens -- nothing to fetch.")

    smart_api = login()

    quotes = {}
    # SmartAPI's quote endpoint takes up to ~50 tokens per call; chunk accordingly.
    CHUNK = 50
    for i in range(0, len(tokens), CHUNK):
        chunk = tokens[i:i + CHUNK]
        try:
            resp = smart_api.getMarketData("FULL", {"NSE": chunk})
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR fetching chunk {i // CHUNK}: {type(exc).__name__}")
            continue
        for item in (resp or {}).get("data", {}).get("fetched", []):
            token = item.get("symbolToken")
            sym = token_map.get(token)
            if not sym:
                continue
            ltp = item.get("ltp")
            close = item.get("close")  # previous close, per SmartAPI's FULL quote shape
            chg = (ltp - close) if (ltp is not None and close) else None
            chg_pct = (chg / close * 100) if (chg is not None and close) else None
            quotes[sym] = {
                "ltp": ltp, "open": item.get("open"), "high": item.get("high"),
                "low": item.get("low"), "close": close, "chg": chg, "chg_pct": chg_pct,
                "volume": item.get("tradeVolume"),
            }
        time.sleep(RATE_LIMIT_SLEEP)

    out = {"updated_at": datetime.now(timezone.utc).isoformat(), "quotes": quotes}
    out_path = SITE_DATA / "live.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(out, f)
    print(f"Wrote {len(quotes)} live quotes to {out_path}")
    check_history_after_quotes(smart_api, quotes)


if __name__ == "__main__":
    main()

"""Per-stock risk/return metrics, computed from the long price history in data/price_history/
(see fetch_price_history.py), not from the ~1-year F&O panel in data/daily/.

Writes data/stock_metrics.json: {sym: {...metrics...}}, which build.py merges into each
stock's site/data/history/<sym>.json and into site/data/latest.json (a few headline fields,
for the screener).

A note on "delta": delta is an options Greek -- it belongs to a specific option contract
(its strike and expiry), not to the underlying stock itself, so there's no single "delta of
RELIANCE" the way there's a single volatility or beta. The stock-level analogue of "how much
does this move relative to the market" is beta, which is included. A literal delta would
need to be computed per contract (via Black-Scholes off the option chain's premiums) -- left
as a possible follow-up on the per-stock option chain view, not a market-wide metric.

Everything here is computed from daily closing prices only (no intraday), and metrics that
need more history than we have (e.g. a 5-year return when only 2 years exist) are reported
as None with the actual data span recorded in `data_years`, rather than silently guessed.
"""
import json

import numpy as np
import pandas as pd

from config import ROOT, SITE_DATA

PRICE_HIST = ROOT / "data" / "price_history"
OUT = ROOT / "data" / "stock_metrics.json"
BENCH_SYM = "NIFTY50"
TRADING_DAYS = 252


def _load(sym: str) -> pd.Series | None:
    p = PRICE_HIST / f"{sym}.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text())
    s = pd.Series(d["close"], index=pd.to_datetime(d["dates"]), dtype="float64")
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s.dropna()


def _trailing_return(close: pd.Series, days: int) -> float | None:
    if len(close) < 2:
        return None
    cutoff = close.index[-1] - pd.Timedelta(days=days)
    hist = close[close.index <= cutoff]
    if hist.empty:
        return None  # don't have data that far back -- report None, not a guess
    base = hist.iloc[-1]
    if base <= 0:
        return None
    return float((close.iloc[-1] / base - 1) * 100)


def _cagr(close: pd.Series, years: float) -> float | None:
    if len(close) < 2:
        return None
    cutoff = close.index[-1] - pd.Timedelta(days=years * 365.25)
    hist = close[close.index <= cutoff]
    if hist.empty:
        return None
    actual_years = (close.index[-1] - hist.index[-1]).days / 365.25
    if actual_years < years * 0.9 or hist.iloc[-1] <= 0:
        return None
    return float(((close.iloc[-1] / hist.iloc[-1]) ** (1 / actual_years) - 1) * 100)


def _max_drawdown(close: pd.Series) -> float | None:
    if len(close) < 2:
        return None
    running_max = close.cummax()
    dd = (close / running_max - 1) * 100
    return float(dd.min())


def compute_one(sym: str, close: pd.Series, bench: pd.Series) -> dict:
    ret = close.pct_change().dropna()
    data_years = round((close.index[-1] - close.index[0]).days / 365.25, 2) if len(close) > 1 else 0

    # beta/correlation vs Nifty 50, over whatever history overlaps (capped at 2 years so a
    # stale old regime doesn't dominate the number -- standard practice, not just our history limit)
    beta = corr = None
    if bench is not None:
        joined = pd.concat([close.rename("s"), bench.rename("b")], axis=1).dropna()
        cutoff = joined.index[-1] - pd.Timedelta(days=730) if len(joined) else None
        window = joined[joined.index >= cutoff] if cutoff is not None else joined
        if len(window) >= 60:
            rs, rb = window["s"].pct_change().dropna(), window["b"].pct_change().dropna()
            both = pd.concat([rs, rb], axis=1).dropna()
            if len(both) >= 60 and both.iloc[:, 1].var() > 0:
                beta = float(both.cov().iloc[0, 1] / both.iloc[:, 1].var())
                corr = float(both.corr().iloc[0, 1])

    hi_52w = close[close.index >= close.index[-1] - pd.Timedelta(days=365)]
    ann_vol = float(ret.std() * np.sqrt(TRADING_DAYS) * 100) if len(ret) >= 20 else None

    return {
        "sym": sym,
        "data_years": data_years,
        "first_date": close.index[0].strftime("%Y-%m-%d"),
        "last_date": close.index[-1].strftime("%Y-%m-%d"),
        "ann_volatility_pct": round(ann_vol, 2) if ann_vol is not None else None,
        "daily_std_pct": round(float(ret.std() * 100), 3) if len(ret) >= 20 else None,
        "r_1m_pct": (lambda v: round(v, 2) if v is not None else None)(_trailing_return(close, 30)),
        "r_3m_pct": (lambda v: round(v, 2) if v is not None else None)(_trailing_return(close, 91)),
        "r_1y_pct": (lambda v: round(v, 2) if v is not None else None)(_trailing_return(close, 365)),
        "r_3y_pct": (lambda v: round(v, 2) if v is not None else None)(_trailing_return(close, 365 * 3)),
        "r_5y_pct": (lambda v: round(v, 2) if v is not None else None)(_trailing_return(close, 365 * 5)),
        "cagr_3y_pct": (lambda v: round(v, 2) if v is not None else None)(_cagr(close, 3)),
        "cagr_5y_pct": (lambda v: round(v, 2) if v is not None else None)(_cagr(close, 5)),
        "cagr_since_pct": (lambda v: round(v, 2) if v is not None else None)(
            _cagr(close, max(data_years - 0.05, 0.1)) if data_years >= 0.5 else None),
        "beta_nifty50": round(beta, 2) if beta is not None else None,
        "corr_nifty50": round(corr, 2) if corr is not None else None,
        "max_drawdown_pct": (lambda v: round(v, 2) if v is not None else None)(_max_drawdown(close)),
        "high_52w": float(hi_52w.max()) if len(hi_52w) else None,
        "low_52w": float(hi_52w.min()) if len(hi_52w) else None,
        "off_52w_high_pct": round(float(close.iloc[-1] / hi_52w.max() - 1) * 100, 2) if len(hi_52w) else None,
        "off_52w_low_pct": round(float(close.iloc[-1] / hi_52w.min() - 1) * 100, 2) if len(hi_52w) else None,
    }


def main():
    latest = json.loads((SITE_DATA / "latest.json").read_text())
    symbols = sorted({r["sym"] for r in latest})
    bench = _load(BENCH_SYM)
    if bench is None:
        print("WARNING: no NIFTY50 price history yet -- beta/correlation will be blank. "
              "Run fetch_price_history.py first.")

    out = {}
    n_skipped = 0
    for sym in symbols:
        close = _load(sym)
        if close is None or len(close) < 20:
            n_skipped += 1
            continue
        out[sym] = compute_one(sym, close, bench)

    OUT.write_text(json.dumps(out, separators=(",", ":")))
    years = [v["data_years"] for v in out.values()]
    print(f"Wrote metrics for {len(out)} stocks ({n_skipped} skipped, no/short history). "
          f"History span: {min(years):.1f}-{max(years):.1f} years" if years else "No stocks had usable history.")


if __name__ == "__main__":
    main()

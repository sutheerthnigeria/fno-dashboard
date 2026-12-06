"""
NIFTY-specific OI/PCR feature set + a walk-forward direction classifier, built to replace the
naive SMA20+RSI filter the debit-spread backtest started with (that filter lost money --
see backtest.py's module docstring and the Dec 2026 scoping conversation).

Walk-forward, not a single train/test split: the model is retrained periodically using only
data strictly BEFORE the day it predicts, and never touches a label it couldn't have known
yet at prediction time. This is slower than a single fit but is the only way a direction
signal's backtested performance means anything -- a model fit once on the whole history and
then "backtested" over that same history is just curve-fitting with extra steps.

Known limitation stated plainly: ~267 cached days is a small sample for a classifier (compare
to signals.py's stock-panel model, which pools thousands of stock-days). Expect this model's
edge, if any, to be modest and worth re-checking as more history accumulates -- not something
to size real capital against on this run alone.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

MIN_TRAIN_DAYS = 100     # no trading signal before this many days of history exist
RETRAIN_EVERY = 10       # trading days between retrains (walk-forward, not continuous refit)
PROB_THRESHOLD = 0.55    # only take a direction view when predicted P(up) clears this margin
ROLL_WINDOW = 60         # "distance from high/low" lookback -- 60 trading days, not 52 weeks;
                         # there simply isn't a year of history yet (see module docstring)

FEATURES = ["chg", "rsi14", "dist_hi60", "dist_lo60", "pcr", "pcr_chg",
            "call_oi_chg_pct", "put_oi_chg_pct", "max_pain_gap_pct", "vol_ratio"]


def _nifty_max_pain(chain_rows: list) -> float | None:
    """Same max-pain definition as build.py's max_pain(), reimplemented directly against the
    cached chain's list-of-dicts shape instead of a DataFrame (no need to round-trip through
    pandas for every day just for this)."""
    strikes = [r["strike"] for r in chain_rows]
    if not strikes:
        return None
    ce_oi = {r["strike"]: (r.get("ce_oi") or 0) for r in chain_rows}
    pe_oi = {r["strike"]: (r.get("pe_oi") or 0) for r in chain_rows}
    best_strike, best_pain = None, None
    for s in strikes:
        pain = sum(ce_oi[k] * max(0.0, s - k) for k in strikes) + \
               sum(pe_oi[k] * max(0.0, k - s) for k in strikes)
        if best_pain is None or pain < best_pain:
            best_pain, best_strike = pain, s
    return best_strike


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    up = delta.clip(lower=0).rolling(period).mean()
    down = (-delta.clip(upper=0)).rolling(period).mean()
    rs = up / down.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def build_nifty_features(closes: pd.Series, chains: dict) -> pd.DataFrame:
    """One row per cached day with a chain -- all values computable from that day's own
    close + option chain, nothing forward-looking. Returns a DataFrame indexed by date."""
    rows = {}
    call_oi_prev = put_oi_prev = pcr_prev = None
    chg = closes.pct_change() * 100
    rsi14 = _rsi(closes)
    roll_hi = closes.rolling(ROLL_WINDOW).max()
    roll_lo = closes.rolling(ROLL_WINDOW).min()

    for ds in sorted(chains):
        day = pd.Timestamp(ds)
        spot = closes.get(day)
        if spot is None or pd.isna(spot):
            continue
        day_chain = chains[ds]
        expiries = sorted(day_chain.keys())
        if not expiries:
            continue
        near = day_chain[expiries[0]]
        call_oi = sum((r.get("ce_oi") or 0) for r in near)
        put_oi = sum((r.get("pe_oi") or 0) for r in near)
        total_vol = sum((r.get("ce_vol") or 0) + (r.get("pe_vol") or 0) for r in near)
        pcr = put_oi / call_oi if call_oi else np.nan
        mp = _nifty_max_pain(near)

        r = {
            "chg": chg.get(day, np.nan),
            "rsi14": rsi14.get(day, np.nan),
            "dist_hi60": (spot - roll_hi.get(day, np.nan)) / spot * 100,
            "dist_lo60": (spot - roll_lo.get(day, np.nan)) / spot * 100,
            "pcr": pcr,
            "pcr_chg": (pcr - pcr_prev) if pcr_prev is not None and pd.notna(pcr) else np.nan,
            "call_oi_chg_pct": ((call_oi / call_oi_prev - 1) * 100
                                 if call_oi_prev else np.nan),
            "put_oi_chg_pct": ((put_oi / put_oi_prev - 1) * 100
                                if put_oi_prev else np.nan),
            "max_pain_gap_pct": (spot - mp) / spot * 100 if mp else np.nan,
            "total_vol": total_vol,
        }
        rows[ds] = r
        call_oi_prev, put_oi_prev = call_oi, put_oi
        if pd.notna(pcr):
            pcr_prev = pcr

    df = pd.DataFrame.from_dict(rows, orient="index")
    df.index = pd.to_datetime(df.index)
    df = df.sort_index()
    df["vol_ratio"] = df["total_vol"] / df["total_vol"].rolling(10).mean()
    return df


def walk_forward_direction(features: pd.DataFrame, closes: pd.Series) -> pd.Series:
    """For each day, +1/-1 = take a bullish/bearish view, 0 = no view (insufficient history,
    or the model isn't confident). The model behind this is refit every RETRAIN_EVERY trading
    days using ONLY rows strictly before the day it's about to predict -- see module docstring."""
    dates = features.index
    next_close = closes.reindex(dates).shift(-1)
    label = (next_close > closes.reindex(dates)).astype(float)
    label[next_close.isna()] = np.nan  # last day has no next-day label -- can't be a training row

    X_all = features[FEATURES]
    direction = pd.Series(0, index=dates, dtype=int)
    model, scaler = None, None

    for i, day in enumerate(dates):
        if i >= MIN_TRAIN_DAYS and (model is None or (i - MIN_TRAIN_DAYS) % RETRAIN_EVERY == 0):
            # training rows: strictly before `day`, AND whose label (next day's direction) is
            # itself known strictly before `day` -- i.e. index <= i - 2.
            train_idx = range(0, max(0, i - 1))
            train_rows = X_all.iloc[list(train_idx)].join(label.iloc[list(train_idx)].rename("y"))
            train_rows = train_rows.dropna()
            if len(train_rows) >= MIN_TRAIN_DAYS // 2:
                scaler = StandardScaler().fit(train_rows[FEATURES])
                Xs = scaler.transform(train_rows[FEATURES])
                model = LogisticRegression(max_iter=1000, C=0.5).fit(Xs, train_rows["y"])

        if model is None:
            continue
        x_today = X_all.iloc[[i]]
        if x_today.isna().any(axis=1).iloc[0]:
            continue
        p_up = model.predict_proba(scaler.transform(x_today))[0, 1]
        if p_up >= PROB_THRESHOLD:
            direction.iloc[i] = 1
        elif p_up <= 1 - PROB_THRESHOLD:
            direction.iloc[i] = -1

    return direction

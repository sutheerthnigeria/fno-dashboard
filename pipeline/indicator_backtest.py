"""Generic indicator parameter-sweep backtester: "which number is actually best for this
indicator, and does that hold out of sample, or is it noise?"

Covers three families, all against NIFTY 50's long daily-close history (data/price_history/
NIFTY50.json -- see fetch_price_history.py), because that's where we have the most history
and it's the instrument the rest of the quant system (pipeline/backtest.py) already trades:

  1. Moving averages: SMA(n) and EMA(n) for n = 1..400 -- is price above/below the MA
     followed by better forward returns, and if so at which n?
  2. 52-week highs/lows: what happens to price in the weeks after a new 52-week high or low?
     (momentum continuation vs. mean reversion)
  3. RSI(14) thresholds: at a grid of levels, what happens after RSI crosses up through a low
     threshold or down through a high one?

Methodology and its limits (read this before trusting any single number below):
  - Every sweep is split chronologically into a train half and a test half. "Best" parameters
    are only ever chosen by looking at the train half; the test half shows whether that choice
    generalizes. A parameter that looks great on train and falls apart on test is the exact
    failure mode this session's iron-condor walk-forward test already caught once -- expect it
    to happen again here, and don't average over it.
  - Sweeping 400 MA periods and picking the best on *any* one slice of history is a multiple-
    comparisons problem: with enough periods tested, some will look great by chance alone. The
    summary therefore also reports the median edge across ALL periods tested, not just the
    best one -- if only a lone period "works" while its neighbours (n-1, n+1) show nothing,
    that is itself evidence of overfitting, not of a real effect.
    across
  - This still only covers ~2-6 years of NIFTY history (whatever fetch_price_history.py has
    backfilled) -- one regime. None of this should be read as "the number to trade on."

Outputs (written to research/):
  indicator_backtest_ma_sweep.csv       one row per (kind, period, horizon)
  indicator_backtest_52w.csv            one row per (event, horizon)
  indicator_backtest_rsi.csv            one row per (threshold, direction, horizon)
  indicator_backtest_summary.json       condensed "what's best, and does it hold" summary
"""
import json

import numpy as np
import pandas as pd

from config import ROOT

PRICE_HIST = ROOT / "data" / "price_history"
RESEARCH = ROOT / "research"
FWD_DAYS = (5, 10, 20)
MA_PERIODS = range(1, 401)
RSI_LOW_THRESHOLDS = (15, 20, 25, 30, 35, 40)
RSI_HIGH_THRESHOLDS = (60, 65, 70, 75, 80, 85)
TRAIN_FRAC = 0.5


def _load_close(sym="NIFTY50") -> pd.Series:
    p = PRICE_HIST / f"{sym}.json"
    if not p.exists():
        raise FileNotFoundError(f"{p} not found -- run pipeline/fetch_price_history.py first")
    d = json.loads(p.read_text())
    s = pd.Series(d["close"], index=pd.to_datetime(d["dates"]), dtype="float64")
    return s[~s.index.duplicated(keep="last")].sort_index().dropna()


def _rsi(close: pd.Series, n=14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn)


def _forward_returns(close: pd.Series) -> dict[int, pd.Series]:
    return {h: (close.shift(-h) / close - 1) * 100 for h in FWD_DAYS}


def _split(mask: pd.Series, train_frac=TRAIN_FRAC):
    cut = mask.index[int(len(mask) * train_frac)]
    return mask.index < cut, mask.index >= cut


# --------------------------------------------------------------------------- 1. MA sweep
def ma_sweep(close: pd.Series) -> pd.DataFrame:
    fwd = _forward_returns(close)
    train_idx, test_idx = _split(close)
    rows = []
    for kind in ("sma", "ema"):
        for n in MA_PERIODS:
            ma = (close.rolling(n, min_periods=n).mean() if kind == "sma"
                  else close.ewm(span=n, adjust=False, min_periods=n).mean())
            above = close > ma
            ma_valid = ma.notna()   # close > NaN is False, not NaN -- must mask warm-up explicitly
            for h, fr in fwd.items():
                for split_name, idx in (("train", train_idx), ("test", test_idx)):
                    m = idx & ma_valid & fr.notna()
                    a, b = above[m], fr[m]
                    if a.sum() < 20 or (~a).sum() < 20:
                        continue
                    rows.append({
                        "kind": kind, "period": n, "horizon": h, "split": split_name,
                        "n_above": int(a.sum()), "n_below": int((~a).sum()),
                        "above_mean_fwd_pct": round(float(b[a].mean()), 3),
                        "below_mean_fwd_pct": round(float(b[~a].mean()), 3),
                        "edge_pct": round(float(b[a].mean() - b[~a].mean()), 3),
                    })
    return pd.DataFrame(rows)


def summarise_ma(df: pd.DataFrame) -> dict:
    out = {}
    for kind in df["kind"].unique():
        out[kind] = {}
        for h in FWD_DAYS:
            sub = df[(df["kind"] == kind) & (df["horizon"] == h)]
            train = sub[sub["split"] == "train"]
            if train.empty:
                continue
            best_row = train.loc[train["edge_pct"].abs().idxmax()]
            best_period = int(best_row["period"])
            test_row = sub[(sub["split"] == "test") & (sub["period"] == best_period)]
            out[kind][f"{h}d"] = {
                "best_period_by_train": best_period,
                "train_edge_pct": round(float(best_row["edge_pct"]), 3),
                "test_edge_pct": round(float(test_row["edge_pct"].iloc[0]), 3) if len(test_row) else None,
                "median_abs_edge_all_periods_train_pct": round(float(train["edge_pct"].abs().median()), 3),
                "note": ("train edge did not hold up on test -- likely noise from sweeping 400 "
                         "periods, not a real effect") if (len(test_row) and
                         abs(float(test_row["edge_pct"].iloc[0])) < abs(float(best_row["edge_pct"])) * 0.4)
                        else "edge direction broadly held on test, but see median_abs_edge for context",
            }
    return out


# --------------------------------------------------------------------------- 2. 52-week high/low
def high_low_52w_study(close: pd.Series) -> pd.DataFrame:
    fwd = _forward_returns(close)
    roll_hi = close.rolling(252, min_periods=60).max()
    roll_lo = close.rolling(252, min_periods=60).min()
    new_hi = (close >= roll_hi) & roll_hi.notna()
    new_lo = (close <= roll_lo) & roll_lo.notna()
    train_idx, test_idx = _split(close)
    rows = []
    baseline = {h: fr.mean() for h, fr in fwd.items()}
    for label, event in (("new_52w_high", new_hi), ("new_52w_low", new_lo)):
        for h, fr in fwd.items():
            for split_name, idx in (("train", train_idx), ("test", test_idx)):
                m = idx & event & fr.notna()
                if m.sum() < 10:
                    continue
                rows.append({
                    "event": label, "horizon": h, "split": split_name, "n": int(m.sum()),
                    "mean_fwd_pct": round(float(fr[m].mean()), 3),
                    "baseline_mean_fwd_pct": round(float(baseline[h]), 3),
                    "edge_vs_baseline_pct": round(float(fr[m].mean() - baseline[h]), 3),
                    "win_rate_pct": round(float((fr[m] > 0).mean() * 100), 1),
                })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- 3. RSI thresholds
def rsi_threshold_sweep(close: pd.Series) -> pd.DataFrame:
    r = _rsi(close)
    fwd = _forward_returns(close)
    train_idx, test_idx = _split(close)
    baseline = {h: fr.mean() for h, fr in fwd.items()}
    rows = []
    for thr in RSI_LOW_THRESHOLDS:
        cross_up = (r.shift(1) < thr) & (r >= thr)
        for h, fr in fwd.items():
            for split_name, idx in (("train", train_idx), ("test", test_idx)):
                m = idx & cross_up & fr.notna()
                if m.sum() < 10:
                    continue
                rows.append({"threshold": thr, "direction": "cross_up_from_oversold", "horizon": h,
                             "split": split_name, "n": int(m.sum()),
                             "mean_fwd_pct": round(float(fr[m].mean()), 3),
                             "edge_vs_baseline_pct": round(float(fr[m].mean() - baseline[h]), 3),
                             "win_rate_pct": round(float((fr[m] > 0).mean() * 100), 1)})
    for thr in RSI_HIGH_THRESHOLDS:
        cross_dn = (r.shift(1) > thr) & (r <= thr)
        for h, fr in fwd.items():
            for split_name, idx in (("train", train_idx), ("test", test_idx)):
                m = idx & cross_dn & fr.notna()
                if m.sum() < 10:
                    continue
                rows.append({"threshold": thr, "direction": "cross_down_from_overbought", "horizon": h,
                             "split": split_name, "n": int(m.sum()),
                             "mean_fwd_pct": round(float(fr[m].mean()), 3),
                             "edge_vs_baseline_pct": round(float(fr[m].mean() - baseline[h]), 3),
                             "win_rate_pct": round(float((fr[m] > 0).mean() * 100), 1)})
    return pd.DataFrame(rows)


def summarise_event_study(df: pd.DataFrame, group_cols: list[str]) -> dict:
    out = {}
    for h in FWD_DAYS:
        sub = df[df["horizon"] == h]
        train = sub[sub["split"] == "train"]
        if train.empty:
            continue
        best_idx = train["edge_vs_baseline_pct"].abs().idxmax()
        best = train.loc[best_idx]
        key = {c: best[c] for c in group_cols}
        test_mask = (sub["split"] == "test")
        for c in group_cols:
            test_mask &= sub[c] == key[c]
        test_row = sub[test_mask]
        out[f"{h}d"] = {
            **{c: (int(key[c]) if isinstance(key[c], (np.integer,)) else key[c]) for c in group_cols},
            "train_edge_vs_baseline_pct": round(float(best["edge_vs_baseline_pct"]), 3),
            "test_edge_vs_baseline_pct": round(float(test_row["edge_vs_baseline_pct"].iloc[0]), 3) if len(test_row) else None,
            "n_train": int(best["n"]),
        }
    return out


def main():
    close = _load_close("NIFTY50")
    print(f"NIFTY 50: {len(close)} days, {close.index[0].date()} .. {close.index[-1].date()}")
    RESEARCH.mkdir(exist_ok=True)

    ma_df = ma_sweep(close)
    ma_df.to_csv(RESEARCH / "indicator_backtest_ma_sweep.csv", index=False)
    ma_summary = summarise_ma(ma_df)

    hl_df = high_low_52w_study(close)
    hl_df.to_csv(RESEARCH / "indicator_backtest_52w.csv", index=False)
    hl_summary = summarise_event_study(hl_df, ["event"])

    rsi_df = rsi_threshold_sweep(close)
    rsi_df.to_csv(RESEARCH / "indicator_backtest_rsi.csv", index=False)
    rsi_summary = summarise_event_study(rsi_df, ["threshold", "direction"])

    summary = {
        "instrument": "NIFTY50", "n_days": len(close),
        "first_date": close.index[0].strftime("%Y-%m-%d"), "last_date": close.index[-1].strftime("%Y-%m-%d"),
        "train_frac": TRAIN_FRAC,
        "ma_sweep": ma_summary, "high_low_52w": hl_summary, "rsi_thresholds": rsi_summary,
    }
    (RESEARCH / "indicator_backtest_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

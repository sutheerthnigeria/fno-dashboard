"""What tends to precede a big one-day move in an F&O stock?

Pools every (symbol, day) row in the historical panel build.py already assembles
(futures/options OI, PCR, delivery, max-pain, momentum, ...) and asks: of all those
day-T features, which best separate the days that were followed by a big T+1 move
from the days that weren't? A "big move" is defined relative to the stock's own
volatility (see BIG_MOVE_MIN_PCT / BIG_MOVE_VOL_MULT below), not a flat percentage,
so a historically calm stock and a historically wild one are held to different bars.

Two outputs:
  - leading_factors.json: the ranked, human-readable factor list + methodology.
  - signals.json: today's per-stock probability of a big move tomorrow, using the
    same model, plus which of the top factors are currently in an unusual range
    for that stock's own history.

This is descriptive/statistical, not a trading recommendation -- it reports
historical association, which is not the same as causation or a forecast guarantee.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from config import SITE_DATA

MIN_TRAIN_DAYS = 60          # don't bother running this until there's enough history
BIG_MOVE_MIN_PCT = 3.0       # floor: never call anything below this a "big move"
BIG_MOVE_VOL_MULT = 2.0      # multiple of the stock's own daily realized vol
TOP_N_FACTORS = 12
TOP_N_SIGNALS = 40
FLAG_PCTILE = 0.90           # "unusual" = in the top/bottom 10% of that stock's own history

# rv20 is deliberately NOT a feature: it's used to set the big-move threshold itself
# (see _build_training_frame), so including it as a predictor would be circular.
FEATURES = [
    ("oi_chg",            "Futures OI, prior day's % change"),
    ("pcr",                "Put/Call OI ratio (level)"),
    ("pcr_chg",            "Put/Call OI ratio, prior day's change"),
    ("call_oi_chg_pct",    "Call OI, prior day's % change"),
    ("put_oi_chg_pct",     "Put OI, prior day's % change"),
    ("vol_mult",           "Trading volume vs its 20-day average"),
    ("deliv_mult",         "Delivery volume vs its 20-day average"),
    ("roll",               "Far-month OI roll %"),
    ("basis_pct",          "Futures premium/discount to spot"),
    ("max_pain_gap_pct",   "Spot's distance from the options max-pain strike"),
    ("rsi",                "RSI (14)"),
    ("dist_hi52",          "Distance from 52-week high"),
    ("dist_lo52",          "Distance from 52-week low"),
    ("chg",                "Same-day price move"),
    ("dte",                "Days to expiry"),
]


def _add_52w_distance(p: pd.DataFrame) -> pd.DataFrame:
    if "hi52" in p and "lo52" in p:
        p["dist_hi52"] = (p["close"] / p["hi52"] - 1) * 100
        p["dist_lo52"] = (p["close"] / p["lo52"] - 1) * 100
    return p


def _build_training_frame(p: pd.DataFrame):
    p = _add_52w_distance(p.copy())
    p = p.sort_values(["sym", "date"])
    g = p.groupby("sym", group_keys=False)
    fwd_chg = g["chg"].shift(-1)
    daily_sigma = p["rv20"] / np.sqrt(252) if "rv20" in p else pd.Series(np.nan, index=p.index)
    thr = np.maximum(BIG_MOVE_MIN_PCT, BIG_MOVE_VOL_MULT * daily_sigma)
    big_move = (fwd_chg.abs() >= thr).astype(float)
    big_move[fwd_chg.isna() | thr.isna()] = np.nan

    cols = [f for f, _ in FEATURES if f in p.columns]
    X = p[cols].copy()
    y = big_move
    mask = X.notna().all(axis=1) & y.notna()
    return p.loc[mask, ["sym", "date"] + cols], X.loc[mask], y.loc[mask].astype(int), cols


def _quintile_lift(values: pd.Series, y: pd.Series):
    try:
        q = pd.qcut(values, 5, labels=False, duplicates="drop")
    except ValueError:
        return None
    base = y.mean()
    if base == 0:
        return None
    rates = y.groupby(q).mean()
    if rates.empty:
        return None
    top_bin, bot_bin = rates.index.max(), rates.index.min()
    return {
        "base_rate": float(base),
        "lift_top": float(rates.loc[top_bin] / base),
        "lift_bottom": float(rates.loc[bot_bin] / base),
    }


def _factor_cards(X: pd.DataFrame, y: pd.Series, importances: np.ndarray, cols: list) -> list:
    labels = dict(FEATURES)
    cards = []
    for feat, imp in zip(cols, importances):
        lift = _quintile_lift(X[feat], y)
        if lift is None:
            continue
        hi, lo = lift["lift_top"], lift["lift_bottom"]
        if hi >= lo:
            direction, lift_val = "high", hi
        else:
            direction, lift_val = "low", lo
        clean_signal = lift_val >= 1.10  # a simple quintile split actually separates the two groups
        note = (f"Days with an unusually {direction} '{labels.get(feat, feat)}' were "
                f"followed by a big move about {lift_val:.1f}x as often as a typical day."
                if clean_signal else
                "Matters to the model (likely through a non-linear or expiry-cycle effect), "
                "but doesn't split cleanly into a simple 'high value / low value' story.")
        cards.append({
            "feature": feat,
            "label": labels.get(feat, feat),
            "importance": round(float(imp), 4),
            "base_rate_pct": round(lift["base_rate"] * 100, 2),
            "direction": direction if clean_signal else None,
            "lift": round(lift_val, 2) if clean_signal else None,
            "note": note,
        })
    cards.sort(key=lambda c: -c["importance"])
    return cards[:TOP_N_FACTORS]


def _today_scores(p: pd.DataFrame, cols: list, model, cards: list, sym_meta: dict) -> list:
    p = _add_52w_distance(p.copy())
    last = p["date"].max()
    cur = p[p["date"] == last].copy()
    cur = cur.dropna(subset=cols)
    if cur.empty:
        return []
    proba = model.predict_proba(cur[cols])[:, 1]
    cur = cur.assign(score=proba)
    cur = cur.sort_values("score", ascending=False).head(TOP_N_SIGNALS)

    results = []
    for _, row in cur.iterrows():
        flags = []
        for c in cards[:6]:
            feat = c["feature"]
            if feat not in row or pd.isna(row[feat]):
                continue
            series = p[feat].dropna()
            pct = (series < row[feat]).mean()
            is_high_tail = pct >= FLAG_PCTILE
            is_low_tail = pct <= (1 - FLAG_PCTILE)
            if c["direction"] == "high" and is_high_tail:
                flags.append(f"{c['label']} unusually high")
            elif c["direction"] == "low" and is_low_tail:
                flags.append(f"{c['label']} unusually low")
        meta = sym_meta.get(row["sym"], {})
        results.append({
            "sym": row["sym"],
            "name": meta.get("name", row["sym"]),
            "score": round(float(row["score"]), 4),
            "flags": flags,
        })
    return results


def write_signals(p: pd.DataFrame, sym_meta: dict | None = None):
    """p: the full add_metrics() panel from build.py's main(). Writes leading_factors.json
    and signals.json into SITE_DATA. No-ops quietly if there isn't enough history yet."""
    sym_meta = sym_meta or {}
    n_days = p["date"].nunique()
    if n_days < MIN_TRAIN_DAYS:
        print(f"  signals: only {n_days} days of history, need {MIN_TRAIN_DAYS}+ -- skipping")
        return

    train, X, y, cols = _build_training_frame(p)
    if len(X) < 500 or y.sum() < 20:
        print(f"  signals: only {len(X)} usable rows / {int(y.sum())} big-move events -- skipping")
        return

    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import train_test_split

    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=0, stratify=y)
    probe = RandomForestClassifier(n_estimators=300, max_depth=5, min_samples_leaf=100,
                                    class_weight="balanced", random_state=0, n_jobs=-1)
    probe.fit(Xtr, ytr)
    try:
        auc = roc_auc_score(yte, probe.predict_proba(Xte)[:, 1])
    except ValueError:
        auc = None

    model = RandomForestClassifier(n_estimators=400, max_depth=5, min_samples_leaf=100,
                                    class_weight="balanced", random_state=0, n_jobs=-1)
    model.fit(X, y)
    cards = _factor_cards(X, y, model.feature_importances_, cols)

    dates = train["date"]
    leading_factors = {
        "computed_at": pd.Timestamp.utcnow().isoformat(),
        "period": {
            "first_date": dates.min().strftime("%Y-%m-%d"),
            "last_date": dates.max().strftime("%Y-%m-%d"),
            "n_days": n_days,
            "n_rows": len(X),
            "n_symbols": train["sym"].nunique(),
        },
        "definition": (f"A 'big move' is a next-day |close-to-close % change| of at least "
                       f"{BIG_MOVE_MIN_PCT:.0f}% and at least {BIG_MOVE_VOL_MULT:.0f}x the "
                       f"stock's own 20-day realized daily volatility."),
        "base_rate_pct": round(float(y.mean()) * 100, 2),
        "model_auc": round(float(auc), 3) if auc is not None else None,
        "caveat": ("Historical association across all F&O stocks pooled together, not a "
                   "per-stock forecast guarantee and not trading advice."),
        "factors": cards,
    }
    (SITE_DATA / "leading_factors.json").write_text(
        json.dumps(leading_factors, separators=(",", ":"), default=str))

    signals = {
        "date": p["date"].max().strftime("%Y-%m-%d"),
        "computed_at": leading_factors["computed_at"],
        "scores": _today_scores(p, cols, model, cards, sym_meta),
    }
    (SITE_DATA / "signals.json").write_text(
        json.dumps(signals, separators=(",", ":"), default=str))
    print(f"  signals: trained on {len(X)} rows ({int(y.sum())} big moves, "
          f"base rate {signals_base_rate(y):.1f}%), auc={auc}, "
          f"{len(signals['scores'])} symbols scored for tomorrow")


def signals_base_rate(y):
    return float(y.mean()) * 100

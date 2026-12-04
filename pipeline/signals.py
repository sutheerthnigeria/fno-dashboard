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
#
# Each entry: (column, label, mechanism). The mechanism is the market-microstructure
# reasoning for *why* this factor might plausibly precede a big move -- grounded in
# standard options-market theory, not just "the model picked it". Where the theory
# itself is genuinely contested (max pain) or the statistical direction admits more
# than one explanation, that's said plainly rather than overclaiming a single story.
FEATURES = [
    ("oi_chg", "Futures OI, prior day's % change",
     "A sharp rise in futures OI means traders are opening large new leveraged positions, not "
     "just rolling existing ones. Bigger open positions mean bigger forced unwinds if the trade "
     "goes wrong -- margin calls and stop-outs amplify whatever move follows, rather than dampen it."),
    ("pcr", "Put/Call OI ratio (level)",
     "The put/call OI ratio is a crude sentiment gauge: a low PCR (call-heavy) suggests "
     "one-sided bullish positioning with little hedging underneath it, which can mean less "
     "cushion if sentiment reverses; a high PCR can reflect either bearishness or heavy hedging "
     "by longs, which is harder to read from the ratio alone."),
    ("pcr_chg", "Put/Call OI ratio, prior day's change",
     "A fast swing in the ratio -- puts or calls being added much faster than the other side -- "
     "signals a sudden shift in how the market is positioning, which concentrates dealer gamma "
     "exposure on one side and needs to be hedged by trading the underlying."),
    ("call_oi_chg_pct", "Call OI, prior day's % change",
     "Standard OI-interpretation convention reads a call-OI surge alongside a price rise as "
     "'long buildup' (fresh bullish conviction) and a surge against a falling price as 'short "
     "buildup' (writers betting on a ceiling) -- either way, a large, fast change concentrates "
     "fresh option-writer exposure that dealers must delta-hedge, which can accelerate a move "
     "once one starts."),
    ("put_oi_chg_pct", "Put OI, prior day's % change",
     "Mirrors the call-OI logic on the downside: a sudden put-OI surge is either fresh bearish "
     "conviction or protective hedging by existing longs bracing for downside -- both concentrate "
     "dealer short-gamma that amplifies subsequent moves rather than absorbing them."),
    ("vol_mult", "Trading volume vs its 20-day average",
     "A volume spike is the most direct signal that new information has reached the market -- "
     "earnings, a block deal, a rumour -- rather than the ordinary day-to-day noise a 20-day "
     "average represents. Textbook market microstructure: volume is what makes a price move "
     "'informative' rather than just drift."),
    ("deliv_mult", "Delivery volume vs its 20-day average",
     "NSE's delivery % strips out same-day intraday churn and shows what was actually taken into "
     "demat accounts -- a proxy for genuine accumulation or distribution rather than speculative "
     "noise. A delivery spike specifically (not just a volume spike) is the more traditional NSE "
     "signal for investors, as opposed to traders, taking a real position."),
    ("roll", "Far-month OI roll %",
     "This is the share of OI that has already shifted to the next expiry ahead of the current "
     "one rolling off. When it's unusually low, most positions are still sitting in the expiring "
     "series rather than being comfortably carried forward -- which raises the odds of "
     "expiry-driven unwinding or rushed rollover activity distorting the next move."),
    ("basis_pct", "Futures premium/discount to spot",
     "The futures-to-spot gap reflects net positioning cost and cash-and-carry arbitrage pressure; "
     "an unusual premium or discount means the futures market disagrees with spot more than usual, "
     "a gap that arbitrage and rollover activity tend to close one way or the other."),
    ("max_pain_gap_pct", "Spot's distance from the options max-pain strike",
     "Contested territory: 'max pain' theory claims prices drift toward the strike where the most "
     "option value expires worthless; most serious accounts instead attribute real but modest "
     "price 'pinning' near expiry to dealers hedging gamma concentrated at the heavily-traded "
     "strike, not coordinated manipulation. Our data shows the opposite of a pure pinning story: "
     "big moves more often follow spot being unusually far *below* max pain, not close to it -- "
     "more consistent with plain momentum (a stock already trending away from the crowd's "
     "strike keeps trending) than with a gravitational pull toward it. Read this one as the "
     "least settled of the factors here."),
    ("rsi", "RSI (14)",
     "A deeply oversold RSI flags one-sided, stretched selling pressure. That kind of imbalance "
     "tends to resolve sharply rather than drift -- either a reflex bounce as sellers exhaust, or "
     "continuation if the selling reflects a real deteriorating story. RSI flags the imbalance; "
     "it doesn't say which way it breaks."),
    ("dist_hi52", "Distance from 52-week high",
     "Trading well off a 52-week high often means a stock is probing a support zone or testing "
     "whether recent weakness is overdone -- a standoff that, like RSI, tends to resolve as a "
     "sharp move rather than settle quietly."),
    ("dist_lo52", "Distance from 52-week low",
     "The same logic at the other extreme: sitting near a multi-month low is either a "
     "capitulation point due for a bounce or a support level about to give way -- both outcomes "
     "are 'big moves', just in opposite directions."),
    ("chg", "Same-day price move",
     "Volatility clustering is one of the most robust empirical facts in markets: large moves "
     "tend to be followed by more large moves (in either direction) far more often than calm "
     "days are, because whatever drove today's move -- flows, news, forced selling -- often "
     "isn't resolved in a single session."),
    ("dte", "Days to expiry",
     "Expiry week concentrates gamma, forces rollover decisions, and triggers unwinding of "
     "near-month OI all at once -- a genuinely different risk regime from an ordinary mid-series "
     "day, which is why this doesn't reduce to a simple 'closer to expiry = more risk' line."),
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
    # direction of that forward move -- only meaningful where a big move actually
    # happened (big_move == 1); kept separate from the magnitude target so the
    # "is a big move coming" model is never trained to confuse size with sign.
    direction_up = (fwd_chg > 0).astype(float)
    direction_up[fwd_chg.isna()] = np.nan

    cols = [f for f, _, _ in FEATURES if f in p.columns]
    X = p[cols].copy()
    y = big_move
    mask = X.notna().all(axis=1) & y.notna()
    return (p.loc[mask, ["sym", "date"] + cols], X.loc[mask], y.loc[mask].astype(int), cols,
            direction_up.loc[mask])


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


MIN_DIRECTION_EVENTS = 20  # need at least this many big-move events in a quintile to report a split


def _direction_split(values: pd.Series, y: pd.Series, direction_up: pd.Series, which: str):
    """Among rows where `values` was in its top ('high') or bottom ('low') quintile AND a big
    move actually followed (y == 1), what fraction of those moves were up vs down? Returns None
    if there isn't enough history or the quintiles can't be formed."""
    try:
        q = pd.qcut(values, 5, labels=False, duplicates="drop")
    except ValueError:
        return None
    bin_id = q.max() if which == "high" else q.min()
    mask = (q == bin_id) & (y == 1)
    d = direction_up[mask].dropna()
    if len(d) < MIN_DIRECTION_EVENTS:
        return None
    return {"n": int(len(d)), "up_pct": round(float(d.mean()) * 100, 1)}


def _factor_cards(X: pd.DataFrame, y: pd.Series, importances: np.ndarray, cols: list,
                   direction_up: pd.Series) -> list:
    labels = {f: lab for f, lab, _ in FEATURES}
    mechanisms = {f: mech for f, _, mech in FEATURES}
    overall_up = direction_up[y == 1].dropna()
    base_up_pct = round(float(overall_up.mean()) * 100, 1) if len(overall_up) else None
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
        dsplit = _direction_split(X[feat], y, direction_up, direction) if clean_signal else None
        cards.append({
            "feature": feat,
            "label": labels.get(feat, feat),
            "importance": round(float(imp), 4),
            "base_rate_pct": round(lift["base_rate"] * 100, 2),
            "direction": direction if clean_signal else None,
            "lift": round(lift_val, 2) if clean_signal else None,
            "note": note,
            "mechanism": mechanisms.get(feat, ""),
            "direction_split": dsplit,
            "base_up_pct": base_up_pct,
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
        up_votes = []  # direction_split "up_pct" from each flagged factor that has one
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
                if c.get("direction_split"):
                    up_votes.append(c["direction_split"]["up_pct"])
            elif c["direction"] == "low" and is_low_tail:
                flags.append(f"{c['label']} unusually low")
                if c.get("direction_split"):
                    up_votes.append(c["direction_split"]["up_pct"])
        # Directional lean: purely descriptive, averaged across whichever flagged factors
        # have a usable up/down split. Deliberately vague ("leans up/down" vs a number) when
        # votes disagree or sit close to the baseline -- this is not a second probability.
        lean = None
        if up_votes:
            avg_up = sum(up_votes) / len(up_votes)
            spread = max(up_votes) - min(up_votes) if len(up_votes) > 1 else 0
            if spread <= 25:  # flagged factors roughly agree on direction
                if avg_up >= 58:
                    lean = "up"
                elif avg_up <= 42:
                    lean = "down"
        meta = sym_meta.get(row["sym"], {})
        results.append({
            "sym": row["sym"],
            "name": meta.get("name", row["sym"]),
            "score": round(float(row["score"]), 4),
            "flags": flags,
            "lean": lean,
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

    train, X, y, cols, direction_up = _build_training_frame(p)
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
    cards = _factor_cards(X, y, model.feature_importances_, cols, direction_up)

    overall_up = direction_up[y == 1].dropna()
    base_up_pct = round(float(overall_up.mean()) * 100, 1) if len(overall_up) else None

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
        "base_up_pct": base_up_pct,
        "model_auc": round(float(auc), 3) if auc is not None else None,
        "caveat": ("Historical association across all F&O stocks pooled together, not a "
                   "per-stock forecast guarantee and not trading advice."),
        "direction_caveat": ("Each factor's model above only predicts how LIKELY a big move is, "
                             "not which way. The % up/down figures below are a separate, purely "
                             "descriptive split: of the big moves that did follow an unusually "
                             "high or low reading of that factor, what share were up vs down. "
                             f"On its own, a big move is up about {base_up_pct}% of the time "
                             "across all F&O stocks -- treat a factor's split as informative only "
                             "where it sits clearly away from that baseline."),
        "factors": cards,
    }
    (SITE_DATA / "leading_factors.json").write_text(
        json.dumps(leading_factors, separators=(",", ":"), default=str))

    signals = {
        "date": p["date"].max().strftime("%Y-%m-%d"),
        "computed_at": leading_factors["computed_at"],
        "base_up_pct": base_up_pct,
        "scores": _today_scores(p, cols, model, cards, sym_meta),
    }
    (SITE_DATA / "signals.json").write_text(
        json.dumps(signals, separators=(",", ":"), default=str))
    print(f"  signals: trained on {len(X)} rows ({int(y.sum())} big moves, "
          f"base rate {signals_base_rate(y):.1f}%), auc={auc}, "
          f"{len(signals['scores'])} symbols scored for tomorrow")


def signals_base_rate(y):
    return float(y.mean()) * 100

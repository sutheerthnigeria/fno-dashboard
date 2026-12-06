"""
Backtest engine for NIFTY weekly index options.

Scope (deliberately narrow for this first version -- see the Signals page's own honesty
precedent): two defined-risk strategies, chosen in the scoping conversation for fitting
small/learning capital and having a bounded, calculable max loss:

  1. Iron condor (premium selling)   -- sell a call + put spread each week, collect theta.
  2. Debit spread (directional)      -- buy a call or put spread based on a simple trend
                                         filter, pay theta for a shot at the underlying move.

Data sources (all already sitting in this repo, nothing new fetched):
  - data/daily/*.csv.gz          -> NIFTY's own daily close, via the "bench" column every
                                     stock's row already carries (BENCHMARK = "Nifty 50").
  - data/daily_optionchain/*.json.gz -> per-day strike-wise NIFTY option chain (added this
                                     session -- see build.py's cache_option_chain_if_missing).

Known simplifications (stated here, not hidden in the numbers):
  - Fills assume the day's printed close price for each option leg, not a live bid/ask --
    real slippage will be worse, especially on the wings of an iron condor.
  - Costs applied: a flat per-leg slippage in points, plus NSE's options STT (charged on the
    sell side's premium, at expiry on ITM options' intrinsic value) -- both are configurable
    constants below, not a full brokerage/exchange-charge model.
  - No margin/capital-at-risk curve; P&L is reported in points and in INR per lot (75, NIFTY's
    current lot size -- re-verify this before sizing real capital, SEBI revised it twice in
    2024-2026).
  - One trade open at a time per strategy (no concurrent/overlapping positions), to keep the
    first version's risk accounting honest and simple.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd

from config import DAILY, DAILY_OC

LOT_SIZE = 75          # NIFTY lot size as of this writing -- SEBI has revised this twice since
                        # late 2024; re-check before sizing real capital.
STRIKE_STEP = 50        # NIFTY strikes are quoted in steps of 50
SLIPPAGE_PTS = 1.0      # assumed extra cost per leg vs. the printed close, each way
STT_RATE = 0.001        # approx options STT on sell-side premium / ITM settlement value

# Iron condor construction
IC_WING_OTM_PCT = 0.015     # short strikes ~1.5% OTM from spot
IC_WING_WIDTH = 200         # long wings this many points further out (defines max loss)
IC_ENTRY_DAYS_BEFORE_EXP = 4  # enter when the near expiry is this many calendar days away

# Debit spread construction
DS_SPREAD_WIDTH = 100       # long leg this many points ITM of the short leg
DS_HOLD_DAYS = 3            # max trading days held
DS_STOP_LOSS_PCT = 0.5      # exit if debit paid has lost this fraction
DS_MIN_DTE_TO_ENTER = 3     # don't open a new spread with fewer than this many calendar days
                            # of life left -- without this floor, the strategy frequently
                            # bought a spread on the contract's very last day, which is really
                            # a same-day settlement bet, not the intended multi-day directional
                            # hold (this dominated results before the floor was added: 86 of 127
                            # trades were 1-day forced-expiry exits).


def load_nifty_closes() -> pd.Series:
    """Daily NIFTY 50 close, derived from the 'bench' column every stock's row already
    carries (same value for every symbol on a given day) -- no new data source needed."""
    rows = {}
    for f in sorted(DAILY.glob("*.csv.gz")):
        ds = f.name[:10]
        df = pd.read_csv(f, usecols=["bench"])
        if len(df) and pd.notna(df["bench"].iloc[0]):
            rows[ds] = float(df["bench"].iloc[0])
    s = pd.Series(rows)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def load_nifty_chains() -> dict:
    """date-string -> {expiry-string -> [{strike, ce_close, pe_close, ...}, ...]} for NIFTY only."""
    out = {}
    for f in sorted(DAILY_OC.glob("*.json.gz")):
        ds = f.name[:10]
        try:
            by_sym = json.loads(gzip.decompress(f.read_bytes()))
        except Exception:
            continue
        if "NIFTY" in by_sym:
            out[ds] = by_sym["NIFTY"]
    return out


def _nearest_strike(target: float) -> float:
    return round(target / STRIKE_STEP) * STRIKE_STEP


def _chain_lookup(chain_rows: list) -> dict:
    """strike -> row dict, for O(1) lookup."""
    return {r["strike"]: r for r in chain_rows}


def _leg_price(lookup: dict, strike: float, side: str) -> float | None:
    r = lookup.get(strike)
    if r is None:
        return None
    v = r.get(f"{side}_close")
    return float(v) if v is not None else None


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    up = delta.clip(lower=0).rolling(period).mean()
    down = (-delta.clip(upper=0)).rolling(period).mean()
    rs = up / down.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


# --------------------------------------------------------------------------- iron condor

def backtest_iron_condor(closes: pd.Series, chains: dict, otm_pct: float = IC_WING_OTM_PCT,
                          wing_width: float = IC_WING_WIDTH,
                          entry_days_before_exp: int = IC_ENTRY_DAYS_BEFORE_EXP,
                          date_filter: set | None = None) -> pd.DataFrame:
    """date_filter, if given, restricts which dates may be used as ENTRY days (used by the
    walk-forward train/test split below) -- open positions are still managed/settled on any
    date regardless of the filter, since a position entered in-sample doesn't stop existing
    just because its settlement day falls in the held-out range."""
    trades = []
    dates = sorted(d for d in chains if d in closes.index.strftime("%Y-%m-%d").tolist())
    open_trade = None

    for ds in dates:
        day = pd.Timestamp(ds)
        spot = closes.get(day)
        if spot is None or pd.isna(spot):
            continue
        day_chain = chains[ds]
        expiries = sorted(day_chain.keys())
        if not expiries:
            continue
        near_exp = expiries[0]
        dte = (pd.Timestamp(near_exp) - day).days
        lookup = _chain_lookup(day_chain[near_exp])

        # --- manage an open trade: exit at expiry (dte <= 0 means today IS/just passed expiry) ---
        if open_trade is not None:
            if near_exp == open_trade["expiry"] and dte <= 0:
                # settle at today's (expiry day) close
                settle = spot
                ct_otm = max(0.0, settle - open_trade["short_call"])
                ct_wing = max(0.0, settle - open_trade["long_call"])
                pt_otm = max(0.0, open_trade["short_put"] - settle)
                pt_wing = max(0.0, open_trade["long_put"] - settle)
                payoff = open_trade["credit"] - (ct_otm - ct_wing) - (pt_otm - pt_wing)
                stt = STT_RATE * max(ct_otm, pt_otm)  # rough: STT on ITM settlement value
                pnl_pts = payoff - stt
                trades.append({
                    "entry": open_trade["entry_date"], "exit": ds, "strategy": "iron_condor",
                    "pnl_pts": pnl_pts, "pnl_inr": pnl_pts * LOT_SIZE,
                    "credit_pts": open_trade["credit"],
                })
                open_trade = None
            elif near_exp != open_trade["expiry"]:
                # the contract we were holding has already expired and rolled off the chain
                # without us catching the exact settle day above (data gap) -- close it out
                # flat at zero extra P&L beyond entry credit, rather than silently drop it.
                trades.append({
                    "entry": open_trade["entry_date"], "exit": ds, "strategy": "iron_condor",
                    "pnl_pts": open_trade["credit"], "pnl_inr": open_trade["credit"] * LOT_SIZE,
                    "credit_pts": open_trade["credit"], "note": "settlement_day_missed_in_data",
                })
                open_trade = None

        # --- look for a new entry ---
        can_enter = open_trade is None and (date_filter is None or ds in date_filter)
        if can_enter and entry_days_before_exp - 1 <= dte <= entry_days_before_exp + 1:
            short_call = _nearest_strike(spot * (1 + otm_pct))
            short_put = _nearest_strike(spot * (1 - otm_pct))
            long_call = short_call + wing_width
            long_put = short_put - wing_width
            sc, lc = _leg_price(lookup, short_call, "ce"), _leg_price(lookup, long_call, "ce")
            sp, lp = _leg_price(lookup, short_put, "pe"), _leg_price(lookup, long_put, "pe")
            if None not in (sc, lc, sp, lp):
                credit = (sc - lc) + (sp - lp) - SLIPPAGE_PTS * 4
                if credit > 0:
                    open_trade = {
                        "entry_date": ds, "expiry": near_exp, "credit": credit,
                        "short_call": short_call, "long_call": long_call,
                        "short_put": short_put, "long_put": long_put,
                    }

    return pd.DataFrame(trades)


# --------------------------------------------------------------------------- debit spread

def backtest_debit_spread(closes: pd.Series, chains: dict, direction: pd.Series | None = None) -> pd.DataFrame:
    """If `direction` is given (a pd.Series indexed by date, +1/-1/0 for bullish/bearish/no
    view -- see nifty_signals.walk_forward_direction), it replaces the baseline SMA20+RSI
    trend filter below. Keeping both paths lets the two be compared on identical mechanics
    (same spread width, hold period, stop-loss) -- the entry SIGNAL is the only thing that
    changes between the baseline and the ML-driven version."""
    sma20 = closes.rolling(20).mean()
    rsi14 = _rsi(closes)
    trades = []
    dates = sorted(d for d in chains if d in closes.index.strftime("%Y-%m-%d").tolist())
    open_trade = None

    for i, ds in enumerate(dates):
        day = pd.Timestamp(ds)
        spot = closes.get(day)
        if spot is None or pd.isna(spot) or pd.isna(sma20.get(day, np.nan)):
            continue
        day_chain = chains[ds]
        expiries = sorted(day_chain.keys())
        if not expiries:
            continue
        near_exp = expiries[0]
        lookup = _chain_lookup(day_chain[near_exp])

        if open_trade is not None:
            held = i - open_trade["entry_idx"]
            # Mark to market against the HELD contract's own expiry chain, not today's near
            # expiry -- NIFTY strikes are standardized across weeks, so the same strike numbers
            # exist in the new week's chain too, with completely different (much richer) time
            # value. Using today's "lookup" here would silently price the old position against
            # the wrong contract. Once the held expiry rolls out of the quoted window (or we've
            # reached/passed it), settle intrinsically off the spot instead of market prices.
            trade_chain = day_chain.get(open_trade["expiry"])
            trade_dte = (pd.Timestamp(open_trade["expiry"]) - day).days
            expired = trade_chain is None or trade_dte <= 0
            cur_debit = None if expired else _spread_value(_chain_lookup(trade_chain), open_trade)
            stop_hit = cur_debit is not None and cur_debit <= open_trade["debit"] * (1 - DS_STOP_LOSS_PCT)
            time_exit = held >= DS_HOLD_DAYS
            if stop_hit or time_exit or expired:
                if cur_debit is not None:
                    exit_val, reason = cur_debit, ("stop_loss" if stop_hit else "time_exit")
                else:
                    side = open_trade["side"]
                    sign = 1 if side == "ce" else -1
                    long_intr = max(0.0, sign * (spot - open_trade["long_k"]))
                    short_intr = max(0.0, sign * (spot - open_trade["short_k"]))
                    exit_val, reason = long_intr - short_intr, "expired_intrinsic"
                pnl_pts = exit_val - open_trade["debit"] - SLIPPAGE_PTS * 2
                trades.append({
                    "entry": open_trade["entry_date"], "exit": ds, "strategy": "debit_spread",
                    "direction": open_trade["direction"], "pnl_pts": pnl_pts,
                    "pnl_inr": pnl_pts * LOT_SIZE, "debit_pts": open_trade["debit"],
                    "exit_reason": reason,
                })
                open_trade = None

        dte_today = (pd.Timestamp(near_exp) - day).days
        if open_trade is None and dte_today >= DS_MIN_DTE_TO_ENTER:
            if direction is not None:
                dv = direction.get(day, 0)
                bullish, bearish = dv == 1, dv == -1
            else:
                bullish = spot > sma20[day] and rsi14.get(day, 50) < 70
                bearish = spot < sma20[day] and rsi14.get(day, 50) > 30
            if bullish:
                long_k, short_k, side = _nearest_strike(spot), _nearest_strike(spot) + DS_SPREAD_WIDTH, "ce"
            elif bearish:
                long_k, short_k, side = _nearest_strike(spot), _nearest_strike(spot) - DS_SPREAD_WIDTH, "pe"
            else:
                continue
            lp, sp = _leg_price(lookup, long_k, side), _leg_price(lookup, short_k, side)
            if lp is not None and sp is not None:
                debit = (lp - sp) + SLIPPAGE_PTS * 2
                if debit > 0:
                    open_trade = {
                        "entry_date": ds, "entry_idx": i, "expiry": near_exp, "debit": debit,
                        "long_k": long_k, "short_k": short_k, "side": side,
                        "direction": "bullish" if bullish else "bearish",
                    }

    return pd.DataFrame(trades)


def _spread_value(lookup: dict, trade: dict) -> float | None:
    lp = _leg_price(lookup, trade["long_k"], trade["side"])
    sp = _leg_price(lookup, trade["short_k"], trade["side"])
    if lp is None or sp is None:
        return None
    return lp - sp


# --------------------------------------------------------------------------- walk-forward validation

IC_PARAM_GRID = [(otm, width) for otm in (0.010, 0.015, 0.020, 0.025) for width in (100, 150, 200, 250)]


def walk_forward_iron_condor(closes: pd.Series, chains: dict, param_grid=IC_PARAM_GRID,
                              train_frac: float = 0.5) -> dict:
    """Chronological train/test split (not many small folds): with only ~54 trades in the
    whole history, splitting further would leave too few trades per fold to mean anything.
    Grid-search OTM%/wing-width on the train half ONLY, then apply that one fixed choice,
    unchanged, to the held-out test half -- this is the only honest way to tell whether the
    condor's edge is real or just noise the original fixed parameters happened to fit."""
    all_dates = sorted(d for d in chains if d in closes.index.strftime("%Y-%m-%d").tolist())
    split_i = int(len(all_dates) * train_frac)
    split_date = all_dates[split_i]
    train_dates, test_dates = set(all_dates[:split_i]), set(all_dates[split_i:])

    best = None
    for otm, width in param_grid:
        trades = backtest_iron_condor(closes, chains, otm_pct=otm, wing_width=width,
                                       date_filter=train_dates)
        trades = trades[trades["entry"].isin(train_dates)]
        m = summarise(trades)
        score = m.get("profit_factor") if m.get("profit_factor") is not None else -1
        if best is None or score > best["score"]:
            best = {"otm_pct": otm, "wing_width": width, "score": score, "train_metrics": m}

    test_trades = backtest_iron_condor(closes, chains, otm_pct=best["otm_pct"],
                                        wing_width=best["wing_width"], date_filter=test_dates)
    test_trades = test_trades[test_trades["entry"].isin(test_dates)]

    return {
        "split_date": split_date,
        "best_params": {"otm_pct": best["otm_pct"], "wing_width": best["wing_width"]},
        "train_metrics": best["train_metrics"],
        "test_metrics": summarise(test_trades),
        "test_trades": test_trades,
    }


# --------------------------------------------------------------------------- comparison

def summarise(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {"n_trades": 0}
    pnl = trades["pnl_pts"]
    wins = pnl > 0
    equity = pnl.cumsum()
    peak = equity.cummax()
    dd = (equity - peak)
    gross_win = pnl[wins].sum()
    gross_loss = -pnl[~wins].sum()
    return {
        "n_trades": int(len(trades)),
        "win_rate_pct": round(float(wins.mean()) * 100, 1),
        "total_pnl_pts": round(float(pnl.sum()), 1),
        "total_pnl_inr": round(float(pnl.sum()) * LOT_SIZE, 0),
        "avg_pnl_pts": round(float(pnl.mean()), 1),
        "max_drawdown_pts": round(float(dd.min()), 1) if len(dd) else 0.0,
        "profit_factor": round(float(gross_win / gross_loss), 2) if gross_loss > 0 else None,
        "best_trade_pts": round(float(pnl.max()), 1),
        "worst_trade_pts": round(float(pnl.min()), 1),
    }


if __name__ == "__main__":
    import nifty_signals

    closes = load_nifty_closes()
    chains = load_nifty_chains()
    print(f"Loaded {len(closes)} days of NIFTY closes, {len(chains)} days of cached chains")

    ic_trades = backtest_iron_condor(closes, chains)
    ds_baseline_trades = backtest_debit_spread(closes, chains)

    print("\n=== Iron Condor (fixed params, full history) ===")
    print(json.dumps(summarise(ic_trades), indent=2))
    print("\n=== Debit Spread (baseline: SMA20+RSI) ===")
    print(json.dumps(summarise(ds_baseline_trades), indent=2))

    print("\nBuilding NIFTY OI/PCR feature set for the walk-forward direction model...")
    features = nifty_signals.build_nifty_features(closes, chains)
    direction = nifty_signals.walk_forward_direction(features, closes)
    n_calls = int((direction != 0).sum())
    print(f"Walk-forward model took a directional view on {n_calls} of {len(direction)} days "
          f"(first {nifty_signals.MIN_TRAIN_DAYS} days have no view -- training window)")
    ds_ml_trades = backtest_debit_spread(closes, chains, direction=direction)

    print("\n=== Debit Spread (walk-forward OI/PCR model) ===")
    print(json.dumps(summarise(ds_ml_trades), indent=2))

    print("\nWalk-forward validating iron condor parameters (train/test split)...")
    ic_wf = walk_forward_iron_condor(closes, chains)
    print(f"Split date: {ic_wf['split_date']} | chosen on train: {ic_wf['best_params']}")
    print("--- train (in-sample, used to choose params) ---")
    print(json.dumps(ic_wf["train_metrics"], indent=2))
    print("--- test (out-of-sample, params applied blind) ---")
    print(json.dumps(ic_wf["test_metrics"], indent=2))

    out_dir = Path(__file__).resolve().parent.parent / "research"
    out_dir.mkdir(exist_ok=True)
    ic_trades.to_csv(out_dir / "iron_condor_trades.csv", index=False)
    ds_baseline_trades.to_csv(out_dir / "debit_spread_baseline_trades.csv", index=False)
    ds_ml_trades.to_csv(out_dir / "debit_spread_ml_trades.csv", index=False)
    ic_wf["test_trades"].to_csv(out_dir / "iron_condor_walkforward_test_trades.csv", index=False)
    (out_dir / "backtest_summary.json").write_text(json.dumps({
        "iron_condor_fixed_params": summarise(ic_trades),
        "debit_spread_baseline_sma_rsi": summarise(ds_baseline_trades),
        "debit_spread_walkforward_ml": summarise(ds_ml_trades),
        "iron_condor_walkforward": {
            "split_date": ic_wf["split_date"],
            "best_params_chosen_on_train": ic_wf["best_params"],
            "train_metrics": ic_wf["train_metrics"],
            "test_metrics_out_of_sample": ic_wf["test_metrics"],
        },
        "period": {"first_date": str(closes.index.min().date()), "last_date": str(closes.index.max().date())},
    }, indent=2, default=str))
    print(f"\nWrote trade logs + summary to {out_dir}/")

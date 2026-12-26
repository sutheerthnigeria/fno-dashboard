"""Pure end-of-session calculations. Never pass future bars to scan()."""
from datetime import date, timedelta
from statistics import median
from math import isfinite


def investments(records, day):
    groups = {}
    for row in records:
        pub = date.fromisoformat(row["published"])
        # A date without a timestamp is usable from the following day.
        if pub < date.fromisoformat(day) and date.fromisoformat(row["period"]) <= pub:
            groups.setdefault(row["symbol"], {})[row["period"], row["published"]] = row
    peers, results = {}, {}
    for sym, versions in groups.items():
        periods = {p: versions[p, d] for p, d in sorted(versions)}
        r = periods[max(periods)]
        if (date.fromisoformat(day) - date.fromisoformat(r["period"])).days > 190:
            continue
        if r["kind"] not in ("industrial","bank","nbfc"):
            continue
        bank = r["kind"] in ("bank", "nbfc")
        quality, value = ("roe", "pb") if bank else ("roce", "pe")
        history = list(periods.values())[-5:]
        fields = ["revenue_growth", "eps_growth", "pledge", "dilution", "governance",
                  quality, value] + (["gnpa", "capital_ratio"] if bank else ["cfo_profit", "net_debt_ebitda"])
        if len(history) < 3 or not all(isinstance(r.get(k), (float,int)) and isfinite(r[k]) for k in fields):
            continue
        if any(h["kind"]!=r["kind"] or not isinstance(h.get(k),(float,int)) or not isfinite(h[k])
               for h in history for k in [quality, value, "eps_growth"]):
            continue
        if any(h[value] <= 0 for h in history) or not r["sector"]:
            continue
        features = {
            quality + " floor": min(h[quality] for h in history),
            "Sales growth": r["revenue_growth"], "EPS growth": r["eps_growth"],
            "Acceleration": r["eps_growth"] - history[-2]["eps_growth"],
            "Inverse " + value: 1 / r[value],
            "Historical multiple / now": median(h[value] for h in history[:-1]) / r[value],
            "Negative pledge": -r["pledge"], "Negative dilution": -r["dilution"],
        }
        if bank:
            features.update(Capital=r["capital_ratio"], **{"Negative GNPA": -r["gnpa"]})
        else:
            features.update(Conversion=r["cfo_profit"], **{"Negative leverage": -r["net_debt_ebitda"]})
        peers.setdefault((r["sector"], r["kind"]), []).append((sym, r, features))
    for (sector, _), cohort in peers.items():
        for sym, r, values in cohort:
            reasons, points = [], []
            for label, v in values.items():
                pool = [f[label] for _, _, f in cohort]
                rank = 100 * (sum(x < v for x in pool) + pool.count(v) / 2) / len(pool)
                points.append(rank)
                reasons.append(f"{label} {v:.3g} · P{rank:.0f}")
            if r["governance"]:
                reasons.append("Governance flag · excluded")
            results[sym] = dict(symbol=sym, sector=sector, published=r["published"], period=r["period"],
                                reasons=reasons, peers=len(cohort), growth=r["eps_growth"],
                                acceleration=values["Acceleration"],
                                score=round(sum(points)/len(points), 1) if len(cohort) >= 3 and not r["governance"] else None)
    return results


def scan(days, sectors, funds):
    today = days[-1]
    nifty = 100 * (today["index"] / days[-21]["index"] - 1)
    series, returns, industries = {}, {}, {}
    for symbol in today["bars"]:
        bars = [d["bars"].get(symbol) for d in days[-41:]]
        if not all(bars):
            continue
        # Reject large discontinuities and ex-date reference resets.
        if any(abs(b[3]/a[3]-1) > .25 or abs(b[6]/a[3]-1) > .025 for a,b in zip(bars, bars[1:])):
            continue
        series[symbol] = bars
        ret = returns[symbol] = 100 * (bars[-1][3]/bars[-21][3]-1)
        if symbol in sectors:
            industries.setdefault(sectors[symbol], []).append(ret)
    strength = {k:round(median(v), 2) for k,v in industries.items() if len(v) >= 3}
    rows = {}
    for symbol, bars in series.items():
        o,h,l,c,v,delivery,_ = bars[-1]
        prev = bars[-21:-1]
        high = max(b[1] for b in prev)
        ma = sum(b[3] for b in prev)/20
        vol = v / max(1, median(b[4] for b in prev))
        liquid = median(b[3]*b[4] for b in prev) >= 5e7 and v > 0
        tr = [max(b[1],a[3])-min(b[2],a[3]) for a,b in zip(bars,bars[1:])]
        atr = sum(tr[-14:])/14
        sector = sectors.get(symbol, "Unmapped")
        ret = returns[symbol]
        rs = ret - nifty
        peer = strength.get(sector)
        past = [b[5] for b in prev if b[5] is not None]
        delta = delivery - median(past) if delivery is not None and len(past)>=12 else None
        setups = []
        if c > high:
            setups.append("Breakout")
        if sum(tr[-5:])*3 < .65*sum(tr[-20:-5]) and high*.96 <= c <= high:
            setups.append("Contraction")
        if ma > sum(b[3] for b in bars[-41:-21])/20 and l <= ma < c and c > prev[-1][3]:
            setups.append("Pullback")
        if peer is not None and peer > nifty+3 and ret > peer and c > ma:
            setups.append("Rotation")
        f = funds.get(symbol)
        if f and f["score"] is not None and f["growth"] > 15 and f["acceleration"] > 5 and c > ma:
            setups.append("Earnings")
        trigger = round(h + .01, 2)
        stop = round(max(.01, trigger - 2*atr), 2)
        risk = 100*(trigger-stop)/trigger
        factors = [
            (f"20d vs Nifty {rs:+.1f} pp", max(0,min(35,17.5+rs*1.75))),
            (f"vs industry {ret-peer:+.1f} pp" if peer is not None else "No peer median",
             max(0,min(20,10+ret-peer)) if peer is not None else 0),
            (f"Volume {vol:.2f}× median", min(20,vol*10)),
            (f"Delivery {delta:+.1f} pp" if delta is not None else "No delivery baseline",
             max(0,min(15,7.5+delta*.75)) if delta is not None else 0),
            (f"Close in range {(c-l)/max(.01,h-l):.0%}", 10*(c-l)/max(.01,h-l))]
        score = round(sum(x for _,x in factors),1)
        reasons = [f"{s} · {x:.1f}" for s,x in factors]
        reasons.append(f"Prior high {high:.2f} · SMA20 {ma:.2f}")
        if "Earnings" in setups:
            reasons.append(f"EPS {f['growth']:+}% · acceleration {f['acceleration']:+} pp")
        rows[symbol] = dict(symbol=symbol, sector=sector, setups=setups, reasons=reasons,
                            close=c, trigger=trigger, stop=stop, atr=round(atr,2), risk=round(risk,2),
                            score=score, qualifies=bool(liquid and setups and score>=60 and 0<risk<=10))
    breadth = sum(v>0 for v in returns.values())/max(1,len(returns))
    regime = "Advancing" if nifty>0 and breadth>.55 else "Defensive" if nifty<0 and breadth<.45 else "Mixed"
    return rows, dict(nifty=round(nifty,2), breadth=round(100*breadth), regime=regime, sectors=strength)


def week_for(state, d):
    key = str(d - timedelta(days=d.weekday()))
    weeks = state.setdefault("weeks", {})
    for week, items in weeks.items():
        if week < key:
            for item in items.values():
                if item["status"] in ("Watching","Improving","Missing"):
                    item["status"] = "Expired"
    return weeks.setdefault(key, {})


def update(state, day, rows, funds):
    d = date.fromisoformat(day["date"])
    book = week_for(state,d)
    for sym, row in rows.items():
        if row["qualifies"]:
            book.setdefault(sym, dict(row, first=str(d), history={}, status="Watching"))
    for sym, item in book.items():
        row = rows.get(sym)
        bar = day["bars"].get(sym)
        history = item["history"]
        if str(d) in history:
            continue
        if item["status"] not in ("Invalidated","Triggered") and item["first"] < str(d):
            if not bar or not row:
                item["status"] = "Missing"
            elif bar[2] <= item["stop"]:
                item["status"] = "Invalidated"
            elif bar[1] >= item["trigger"]:
                item["status"] = "Triggered"
            else:
                prior = list(history.values())[-1]
                item["status"] = "Improving" if prior is not None and row["score"]>prior else "Watching"
        history[str(d)] = row["score"] if row else None
        item["score"] = history[str(d)]
        item["close"] = bar[3] if bar else None
    portfolio = state.setdefault("research", {})
    for sym,item in portfolio.items():
        item["status"] = "Stale"
    for sym,f in funds.items():
        if (f["score"] is not None and f["score"] >= 65) or sym in portfolio:
            portfolio[sym] = dict(f,first=portfolio.get(sym,{}).get("first",str(d)),
                                  status="Active" if f["score"] is not None and f["score"]>=65 else "Review")
    state["last"] = str(d)

"""Expanding walk-forward selection with non-overlapping five-session holds."""
from statistics import mean

STRATEGIES = ("Breakout", "Contraction", "Pullback", "Rotation", "Earnings")


def simulate(picks, window):
    daily = [0.0]*5
    trades, missing, turnover = [], 0, 0
    for row in picks:
        sym = row["symbol"]
        prev = row["close"]
        entry = None
        for j, day in enumerate(window):
            bar = day["bars"].get(sym)
            if not bar or abs(bar[6]/prev-1)>.025 or abs(bar[3]/prev-1)>.25:
                missing += 1
                if entry is not None:
                    daily[j] -= prev/entry/5
                    trades.append(-1)
                break
            o,h,l,c = bar[:4]
            if entry is None:
                if h < row["trigger"]:
                    break
                entry = max(o,row["trigger"])*1.002
                prev = entry
                turnover += .2
            exit_now = l <= row["stop"] or j==4
            mark = (min(o,row["stop"]) if j and l<=row["stop"] else row["stop"] if l<=row["stop"] else c)
            if exit_now:
                mark *= .998
                trades.append(mark/entry-1)
                turnover += .2*mark/entry
            daily[j] += (mark-prev)/entry/5
            prev = mark
            if exit_now:
                break
    return daily, trades, turnover, missing


def replay(days, signals):
    runs = {name:[] for name in STRATEGIES}
    walk, choices, benchmarks = [], [], []
    for i in range(40,len(days)-5,5):
        # Choose using completed holds only. Ties follow STRATEGIES order.
        if len(choices) or len(runs["Breakout"])>=4:
            eligible = [k for k in runs if sum(len(x[1]) for x in runs[k])>=3]
            choice = max(eligible,key=lambda k:sum(sum(x[0]) for x in runs[k])) if eligible else "Cash"
            choices.append([days[i]["date"],choice])
        for name in runs:
            picks = [r for r in signals[i] if name in r["setups"]][:5]
            runs[name].append(simulate(picks,days[i+1:i+6]))
        if choices:
            walk.append(runs[choice][-1] if choice!="Cash" else ([0]*5,[],0,0))
        benchmarks.append(days[i+5]["index"]/days[i]["index"])
    runs["Walk-forward"] = walk
    result = {}
    for name, samples in runs.items():
        if not samples:
            continue
        capital = peak = index = 1
        dd = 0
        trades = []
        for (daily, pnl, _, _), change in zip(samples,benchmarks[-len(samples):]):
            start = capital
            index *= change
            trades.extend(pnl)
            for delta in daily:
                capital += start*delta
                peak = max(peak,capital)
                dd = min(dd,capital/peak-1)
        result[name] = dict(holds=len(samples), trades=len(trades), total=round(100*(capital-1),2),
                            drawdown=round(100*dd,2), nifty=round(100*(index-1),2),
                            win=round(100*mean(t>0 for t in trades),1) if trades else None,
                            expectancy=round(100*mean(trades),2) if trades else None,
                            turnover=round(sum(x[2] for x in samples),2), gaps=sum(x[3] for x in samples))
    return dict(stats=result, choices=choices)

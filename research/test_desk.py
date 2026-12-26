import math
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from feeds import collect, parse, read, save
from model import investments, update, week_for
from replay import simulate
from run import build, render, main


def fixture():
    days = []
    d = date(2025, 8, 1)
    while len(days)<110:
        if d.weekday()<5:
            i = len(days)
            bars = {}
            for j in range(36):
                base = 130+j*12
                def price(t):
                    return round(base*math.exp((.001+j%5*.001)*t+.03*math.sin((t+j)/4)),2)
                c, p = price(i),price(i-1)
                bars[f"SIM{j:02}"] = [p,round(max(c,p)*1.004,2),round(min(c,p)*.996,2),
                                    c,1000000+100000*(i+j)%1300000,35+(i+j)%25,p]
            days.append(dict(date=str(d),bars=bars,index=24000+i*12))
        d+=timedelta(days=1)
    sectors = {s:["Industrials","Banks","Consumer"][i//12] for i,s in enumerate(bars)}
    filings = []
    for j,s in enumerate(bars):
        for k,period in enumerate(["2025-03-31","2025-06-30","2025-09-30"]):
            filings.append(dict(symbol=s,sector=sectors[s],kind="bank" if sectors[s]=="Banks" else "industrial",
                published=str(date.fromisoformat(period)+timedelta(days=35)),period=period,
                roce=10+j,roe=12+j,eps_growth=8+j*k,revenue_growth=5+j,pledge=36-j,
                dilution=3-j/12,governance=j==8,pe=50-j+k,pb=5-j/10+k/10,
                cfo_profit=.45+j/40,net_debt_ebitda=4-j/10,capital_ratio=14+j/5,gnpa=4-j/10))
    return days,sectors,[["SIM01","14-Jan-2026","Illustrative dividend"]],filings


class Tests(unittest.TestCase):
    def test_dates_and_lenders(self):
        *_, filings = fixture()
        self.assertFalse(investments(filings,"2025-11-04"))
        ranks = investments(filings,"2025-11-05")
        self.assertIsNone(ranks["SIM08"]["score"])
        self.assertIn("GNPA",str(ranks["SIM15"]))
        self.assertNotIn("leverage",str(ranks["SIM15"]))
        self.assertFalse(investments(filings,"2026-05-01"))

    @patch.dict(os.environ, {"REPORT_BASE":"https://mirror.example","EXCHANGE_BASE":"","UPSTOX_ANALYTICS_TOKEN":"","RESEARCH_RSS":"","RESEARCH_DIRECTORY":"","RESEARCH_PROVIDER":"archive"})
    def test_full_run(self):
        days, sectors, actions, filings = fixture()
        with tempfile.TemporaryDirectory() as tmp, patch("run.collect",return_value=days), \
                patch("run.context",return_value=(sectors,actions,filings)):
            main(Path(tmp))
            path = Path(tmp)/"desk"
            first = read(path/"state.gz")
            self.assertTrue(first["research"])
            self.assertGreater(len(first["weeks"]),8)
            main(Path(tmp))
            self.assertEqual(first,read(path/"state.gz"))
            html = (path/"report.html").read_text(encoding="utf8")
            self.assertIn("Walk-forward",html)
            self.assertNotIn("/*APP*/",html)
            with patch("run.collect",side_effect=RuntimeError):
                self.assertRaises(RuntimeError,main,Path(tmp))
            self.assertEqual(html,(path/"report.html").read_text(encoding="utf8"))

    def test_setup_lifecycle(self):
        state = {}
        def tick(d,score,h,l):
            day = dict(date=d,bars={"X":[99,h,l,99]})
            row = dict(qualifies=True,score=score,trigger=101,stop=95,reasons=[score])
            update(state,day,{"X":row},{})
            return list(state["weeks"].values())[-1]["X"]
        item = tick("2026-01-05",70,102,94)
        self.assertEqual(tick("2026-01-06",80,100,97)["status"],"Improving")
        self.assertEqual(tick("2026-01-07",60,102,94)["status"],"Invalidated")
        self.assertEqual(item["reasons"],[70])
        self.assertEqual(len(item["history"]),3)
        old = tick("2026-01-12",70,102,97)
        tick("2026-01-19",70,102,97)
        self.assertEqual(old["status"],"Expired")
        self.assertEqual(tick("2026-01-20",70,102,97)["status"],"Triggered")

    @patch.dict(os.environ, {"REPORT_BASE":"", "REPORT_TOKEN":""})
    def test_unset_action_secrets(self):
        with patch("archive.archive_days",return_value=[{"date":"2026-12-24"}]), patch("feeds.get") as get:
            self.assertEqual(len(collect(None,date(2026,12,24),[])),1)
            self.assertRaises(RuntimeError,collect,None,date(2026,12,31),[])
            get.assert_not_called()

    @patch.dict(os.environ, {"REPORT_BASE":"https://mirror.example","REPORT_TOKEN":"fake"})
    def test_holiday_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp, patch("feeds.get") as get:
            get.return_value=b'{"CM":[{"tradingDate":"25-Dec-2025"}]}'
            save(Path(tmp)/"2025-12-24.json.gz",dict(date="2025-12-24"))
            self.assertEqual(len(collect(Path(tmp),date(2025,12,25),[],1)),1)
            self.assertRaises(RuntimeError,collect,Path(tmp),date(2025,12,26),[],1)

    def test_monday_closure(self):
        state = {}
        old = week_for(state,date(2026,1,23))
        old["X"] = {"status":"Improving"}
        self.assertEqual(week_for(state,date(2026,1,26)),{})
        self.assertEqual(old["X"]["status"],"Expired")

    def test_reports(self):
        cash = b"SYMBOL, SERIES, DATE1,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,CLOSE_PRICE,TTL_TRD_QNTY,PREV_CLOSE,DELIV_PER\nX, EQ, 24-Dec-2025,110,112,109,111,1200000,109,-"
        index = b"Index Name,Index Date,Closing Index Value\nNifty 50,24-12-2025,25000"
        self.assertIsNone(parse(date(2025,12,24),cash,index,1)["bars"]["X"][5])
        self.assertRaises(ValueError,parse,date(2025,12,25),cash,index,1)
        self.assertRaises(ValueError,parse,date(2025,12,24),cash,index)

    def test_costs_and_ambiguity(self):
        pick = dict(symbol="X",close=99,trigger=100,stop=96)
        day = dict(bars={"X":[99,101,95,100,1,1,99]})
        _,trades,_,_ = simulate([pick],[day]*5)
        self.assertLess(trades[0],-.04)

    def test_no_future_leak(self):
        days,sectors,actions,filings = fixture()
        early = build(days[:-5],sectors,actions,filings,{},[])
        later = build(days,sectors,actions,filings,{},[])
        self.assertTrue(early["replay"]["choices"])
        self.assertEqual(early["replay"]["choices"],later["replay"]["choices"][:-1])
        self.assertTrue(later["today"])
        self.assertNotIn("</script><x>",render({"test":"</script><x>"}))


if __name__ == "__main__":
    unittest.main()

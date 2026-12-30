import gzip
import json
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import upstox as u
from disclosures import parse_rss, quarter, snapshots


class Tests(unittest.TestCase):
    def test_master(self):
        def master(url):
            venue = url.split("/")[-1][:3]
            ids = ["INE000A01001","INF000A01001","INE000A20021"]
            if venue=="BSE":
                ids.append("INE111A01001")
            return gzip.compress(json.dumps([dict(segment=venue+"_EQ",isin=k,
                trading_symbol=venue+str(i),instrument_key=venue+"_EQ|"+k)
                for i,k in enumerate(ids)]).encode())
        entries, instruments = u.universe(master)
        self.assertEqual(len(entries),2)
        self.assertEqual(len(instruments),3)
        self.assertEqual(entries["INE000A01001"][1],"NSE0")
        self.assertEqual(entries["INE111A01001"][1],"BSE:BSE3")

    def test_stale_and_duplicate_venue(self):
        ts = datetime(2026,12,24,tzinfo=u.IST).timestamp()*1000
        def api(route,**params):
            return {k:dict(instrument_token=k,live_ohlc=dict(ts=ts,open=10,high=11,
                low=9,close=10,volume=100)) for k in params["instrument_key"].split(",")}
        keys = ["NSE_EQ|ID","BSE_EQ|ID"]
        self.assertFalse(u.current(api,keys,"2026-12-25"))
        quotes = u.current(api,keys,"2026-12-24")
        pairs = u.paired({"ID":(keys[0],"A")},{keys[1]:"B"},quotes)
        self.assertEqual(pairs[0]["share"],50)

    def test_rss(self):
        doc = b"<rss><channel><item><title>Example</title><link>https://notbseindia.com/path</link><description>&lt;br&gt;EPS</description></item></channel></rss>"
        item, = parse_rss(doc,"BSE","2026-12-24")
        self.assertEqual(item["url"],"")
        self.assertEqual(item["detail"],"EPS")
        self.assertRaises(ValueError,parse_rss,b"<!DOCTYPE x><rss/>","NSE","")

    def test_fundamentals(self):
        data = {"income_statement":[{"category":k,"history":[{"value":v,"period":"Sep 2025"},
                {"value":120,"period":"Sep 2026"}]} for k,v in [("revenue",100),("net_profit",-1)]]}
        self.assertEqual(quarter(data)["salesGrowth"],20)
        self.assertIsNone(quarter(data)["profitGrowth"])
        def api(route,**kwargs):
            return {"profile":{"sector":"Tech"},"key-ratios":[{"name":"ROE","company_value":"12%"}],
                    "income-statement":data,"corporate-actions":[{"expiry_date":"03 Jan 2027","name":"Dividend"}]}[route.split("/")[-1]]
        api.remaining,api.deadline = 40,time.monotonic()+100
        actions, sectors = [], {}
        with tempfile.TemporaryDirectory() as tmp:
            row, = snapshots(api,Path(tmp),{"ID":("KEY","EX")},{"bars":{}},
                             date(2026,12,24),sectors,actions,[])
            self.assertEqual(actions[0][0],"EX")
            self.assertEqual(row["ratios"]["ROE"],"12%")
            self.assertNotIn("published",row)

    def test_staged_history_and_resume(self):
        end = date(2026,12,24)
        history = {str(end-timedelta(days=i)):[99,101,98,100,1000000] for i in range(70)}
        primary = {str(i):("NSE_EQ|"+str(i),"S"+str(i)) for i in range(3100)}
        instruments = {k:s for k,s in primary.values()}
        instruments["BSE_EQ|0"] = "B"
        api = u.API()
        with tempfile.TemporaryDirectory() as tmp, patch("upstox.universe",return_value=(primary,instruments)), \
                patch("upstox.candles",return_value=history) as candles, \
                patch("upstox.current",return_value={k:history[str(end)] for k in instruments}):
            for n in (1350,2700,3100):
                days,_,info,pairs = u.panel(Path(tmp),end,[],api)
                self.assertEqual(info["history"],n)
                self.assertEqual(len(days[0]["bars"]),n)
                self.assertEqual(len(pairs),1)
            self.assertEqual(candles.call_count,3103)

    def test_private_build_with_broker(self):
        from run import main
        from feeds import read
        import os
        end = date(2026,12,24)
        history = {str(end-timedelta(days=i)):[99,101,98,100,1000000] for i in range(65)}
        primary = {str(i):("NSE_EQ|"+str(i),"S"+str(i)) for i in range(3100)}
        keys = {k:s for k,s in primary.values()}
        keys["BSE_EQ|0"] = "SECOND"
        class FixtureAPI:
            remaining = 1750
            deadline = time.monotonic()+900

            def __call__(self, route, **params):
                if "historical-candle" in route:
                    return {"candles":[[d+"T00:00:00+05:30",*bar,0] for d,bar in history.items()]}
                if "market-quote" in route:
                    ts = datetime(2026,12,24,tzinfo=u.IST).timestamp()*1000
                    return {k:dict(instrument_token=k,live_ohlc=dict(ts=ts,open=99,high=107,
                                low=98,close=106,volume=3000000)) for k in params["instrument_key"].split(",")}
                self.remaining -= 1
                return {"profile":{"sector":"Tech"},"key-ratios":[{"name":"ROE","company_value":"12%"}],
                    "income-statement":{"income_statement":[{"category":cat,"history":[{"period":"Sep 2026","value":100}]}
                        for cat in ("revenue","net_profit")]},
                    "corporate-actions":[{"expiry_date":"04 Jan 2027","name":"Dividend"}]}[route.split("/")[-1]]
        rss = b"<rss><channel><item><title>Test report</title></item></channel></rss>"
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,
                {"RESEARCH_PROVIDER":"upstox","UPSTOX_ANALYTICS_TOKEN":"test-only","RESEARCH_RSS":"1","REPORT_BASE":"","FUND_URL":""}), \
                patch("upstox.universe",return_value=(primary,keys)), patch("run.datetime") as now, \
                patch("run.API",return_value=FixtureAPI()), patch("disclosures.get",return_value=rss):
            now.now.return_value = datetime(2026,12,24,20,tzinfo=u.IST)
            main(Path(tmp))
            path = Path(tmp)/"desk"
            self.assertEqual(read(path/"broker-state.gz")["last"],str(end))
            page = (path/"report.html").read_text(encoding="utf8")
            self.assertIn('"quoted":3100',page)
            self.assertIn("Test report",page)
            self.assertIn("Dividend",page)
            self.assertNotIn("test-only",page)

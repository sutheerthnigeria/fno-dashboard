import contextlib
import io
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import angel
import run
from feeds import read

CLIENT_ENV = {k:"fixture-secret" for k in angel.SECRETS}
CLIENT_ENV.update(RESEARCH_PROVIDER="",UPSTOX_ANALYTICS_TOKEN="",RESEARCH_RSS="",
                  REPORT_BASE="",FUND_URL="",FINAL_SLOT="")
END = date(2025,12,24)
DATES = [str(END-timedelta(days=i)) for i in range(69,-1,-1)]


class Client:
    def __init__(self):
        self.requests = []

    def getCandleData(self,params):
        print("private SDK diagnostic")
        self.requests.append(params)
        return dict(status=True,data=[[d+"T00:00:00+05:30",100,102,99,101,1000000]
                      for d in DATES if params["fromdate"][:10]<=d<=params["todate"][:10]])


class AngelTests(unittest.TestCase):
    def test_provider(self):
        with patch.dict(os.environ,CLIENT_ENV):
            self.assertTrue(angel.enabled())
            os.environ["SMARTAPI_MPIN"] = ""
            self.assertRaises(ValueError,angel.enabled)
            os.environ["RESEARCH_PROVIDER"] = "upstox"
            self.assertFalse(angel.enabled())

    def test_token_requires_both_exchange_and_symbol(self):
        master = [dict(exch_seg="NSE",token=99926000,symbol="Nifty 50"),
                  dict(exch_seg="NSE",token="1",symbol="AAA-EQ"),
                  dict(exch_seg="BSE",token="1",symbol="OTHER")]
        directory = {"ID":dict(NSE="AAA",NSESeries="EQ",NSEToken="1",BSE="AAA",BSEToken="1")}
        self.assertEqual(angel.resolve(master,directory),("99926000",{"NSE_EQ|ID":("NSE","1")}))

    def test_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = [0.]
            def sleep(t):
                clock[0] += t
            guard = angel.Budget(Path(tmp),lambda:clock[0],sleep)
            self.assertTrue(guard.acquire())
            self.assertTrue(guard.acquire())
            self.assertGreaterEqual(clock[0],.43)
            guard.times = [clock[0]]*4600
            guard.persist()
            new = angel.Budget(Path(tmp),lambda:clock[0],sleep)
            self.assertFalse(new.acquire())
            clock[0]+=3602
            self.assertTrue(angel.Budget(Path(tmp),lambda:clock[0],sleep).acquire())

    def test_candles_and_auth_failure(self):
        client = Client()
        capture = io.StringIO()
        with contextlib.redirect_stdout(capture):
            data = angel.history(client,"BSE","123",DATES[0],DATES[-1])
        self.assertEqual(capture.getvalue(),"")
        self.assertEqual(client.requests[0]["interval"],"ONE_DAY")
        self.assertEqual(data[DATES[0]][3],101)
        client.getCandleData = lambda _:dict(status=False,errorcode="AG8001")
        self.assertRaises(PermissionError,angel.history,client,"BSE","123",DATES[0],DATES[-1])

    def test_resume_compare_and_increment(self):
        client = Client()
        primary = {"A":("NSE_EQ|A","ABC"),"B":("BSE_EQ|B","BSE:XYZ")}
        tokens = {"NSE_EQ|A":("NSE","2"),"BSE_EQ|A":("BSE","1"),"BSE_EQ|B":("BSE","3")}
        instruments = {"BSE_EQ|A":"ABC"}
        nifty = {d:[99,101,98,100,0] for d in DATES}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            def scan(limit,dates):
                budget = angel.Budget(path,sleep=lambda _:None)
                budget.remaining = limit
                return angel.refresh(path,client,budget,dates,nifty,primary,instruments,tokens,[])
            self.assertIsNone(scan(1,DATES[:-1]))
            self.assertEqual(len(read(path/"checked.gz")),1)
            days,info,pairs = scan(2,DATES[:-1])
            self.assertEqual(len(client.requests),3)
            self.assertEqual(info["quoted"],2)
            self.assertEqual(pairs[0]["share"],50)
            self.assertIn("BSE:XYZ",days[0]["bars"])
            scan(3,DATES[:-1])
            self.assertEqual(len(client.requests),3)
            scan(3,DATES)
            self.assertEqual(client.requests[-1]["fromdate"],DATES[-1]+" 09:00")

    @patch.dict(os.environ,CLIENT_ENV)
    def test_report_isolation(self):
        from test_desk import fixture
        days,_,_,_ = fixture()
        info = dict(provider="Angel One SmartAPI",history=36,listed=36)
        with tempfile.TemporaryDirectory() as tmp, patch("angel.collect",return_value=(days,info,[])) as fetch, \
                patch("run.API",side_effect=AssertionError("No Upstox login")):
            root = Path(tmp)
            run.main(root)
            self.assertTrue((root/"desk/angel-state.gz").exists())
            report = root/"desk/report.html"
            html = report.read_text(encoding="utf8")
            self.assertIn("Angel One SmartAPI",html)
            self.assertNotIn("fixture-secret",html)
            fetch.return_value = None
            run.main(root)
            self.assertEqual(report.read_text(encoding="utf8"),html)
            os.environ["FINAL_SLOT"] = "true"
            self.assertRaises(RuntimeError,run.main,root)

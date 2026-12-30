"""Exercise the live workflow's opt-in comparison without broker access."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import check_angel
from upstox import IST
from datetime import datetime, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"pipeline"))
import fetch_live
import smartapi_auth
sys.path.pop(0)


class SameSessionTests(unittest.TestCase):
    def session(self):
        client = Mock()
        yesterday = (datetime.now(IST).date()-timedelta(days=1)).isoformat()
        client.getMarketData.return_value = {"status":True,"data":{"fetched":[
            {"symbolToken":"11536","ltp":100,"close":98,"volume":1000}]}}
        client.getCandleData.return_value = {"status":True,"data":[
            [yesterday+"T00:00:00+05:30",99,101,98,100,1000]]}
        return client

    def test_standalone_comparison(self):
        client = self.session()
        with patch.dict(os.environ,{k:"fixture" for k in check_angel.angel.SECRETS}), \
             patch.object(smartapi_auth,"login",return_value=client) as login, \
             patch("check_angel.time.sleep"):
            self.assertEqual(check_angel.check(),"historical_pass")
            login.assert_called_once()
            client.getMarketData.assert_called_once_with("FULL",{"NSE":["11536"]})
            self.assertEqual([c.args[0]["exchange"] for c in client.getCandleData.call_args_list],
                             ["NSE","NSE","BSE"])

    def test_live_snapshot_survives_history_failure(self):
        client = self.session()
        client.getCandleData.side_effect = RuntimeError("private response")
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"CHECK_ANGEL_HISTORY":"true"}), \
             patch.object(fetch_live,"SITE_DATA",Path(tmp)), patch.object(fetch_live,"load_universe",return_value=["TCS"]), \
             patch.object(fetch_live,"login",return_value=client) as login, patch("fetch_live.time.sleep"), \
             patch.object(fetch_live,"load_scrip_master",return_value=[
                 {"exch_seg":"NSE","symbol":"TCS-EQ","token":"11536"}]),contextlib.redirect_stdout(output):
            fetch_live.main()
            login.assert_called_once()
            client.getCandleData.assert_called_once()
            result = json.loads((Path(tmp)/"live.json").read_text())
            self.assertEqual(result["quotes"]["TCS"]["ltp"],100)
            self.assertNotIn("private response",output.getvalue())
            self.assertNotIn("history",result)
            self.assertIn("index_failed",output.getvalue())

    def test_default_and_empty_do_not_query_history(self):
        client = self.session()
        with patch.dict(os.environ,{"CHECK_ANGEL_HISTORY":"false"}):
            fetch_live.check_history_after_quotes(client,{"TCS":{}})
        with patch.dict(os.environ,{"CHECK_ANGEL_HISTORY":"true"}):
            fetch_live.check_history_after_quotes(client,{})
        client.getCandleData.assert_not_called()

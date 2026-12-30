import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from equity_discovery import make_rows, parse_zip
from weekly_discovery import update


class EquityTests(unittest.TestCase):
    def test_udiff_parse(self):
        csv = ("TckrSymb,SctySrs,ClsPric,PrvsClsgPric,OpnPric,HghPric,LwPric,TtlTradgVol,TtlTrfVal\n"
               "TEST,EQ,100,99,99,101,98,200000,20000000\n"
               "OTHER,BE,10,10,10,10,10,100,1000\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("bhav.csv", csv)
        frame = parse_zip(buf.getvalue())
        self.assertEqual(frame.sym.tolist(), ["TEST"])

    def test_panel_to_weekly(self):
        dates = pd.bdate_range("2025-01-01", periods=270).strftime("%Y-%m-%d").tolist()
        panel = pd.DataFrame({"date": dates, "sym": "TEST",
                              "close": [100 + i * .2 for i in range(270)], "volume": 200000})
        bench = {"dates": dates, "close": [100] * 270}
        rows = make_rows(panel, {}, dates[-1], bench,
                         {"TEST": dict(roce_pct=18, debt_equity=.5, revenue_cagr_3y_pct=12, pe=20)})
        state = update({}, rows, dates[-1])
        self.assertIn("TEST", next(iter(state["weeks"].values()))["invest"])
        json.dumps(state, allow_nan=False)


if __name__ == "__main__":
    unittest.main()

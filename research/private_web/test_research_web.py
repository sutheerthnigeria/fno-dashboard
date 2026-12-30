import datetime as dt
import sqlite3
import tempfile
import unittest
from pathlib import Path

from research_web_build import scan, watchlist


class DashboardTests(unittest.TestCase):
    def test_scan_rejects_small_universe(self):
        with self.assertRaises(ValueError):
            scan({"ABC":{"2026-01-01":[10,11,9,10,100,None]}})

    def test_watchlist_keeps_original_and_updates_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            row=dict(symbol="ABC",strategy="Momentum breakout",score=60,
                     trigger=12,invalidation=8,status="Watching",reasons=["Original"])
            bars={"ABC":{"2026-12-21":[10,11,9,10,100,None],
                         "2026-12-22":[10,13,9,12,100,None],
                         "2026-12-23":[10,11,7,7,100,None]}}
            watchlist(root,"2026-12-21",[row],bars)
            later=dict(row,score=70,reasons=["Updated"])
            weeks=watchlist(root,"2026-12-22",[later],bars)
            item=weeks["2026-12-21"][0]
            self.assertEqual(item["status"],"Triggered")
            self.assertEqual(item["reasons"],["Original"])
            self.assertTrue(item["improving"])
            weeks=watchlist(root,"2026-12-23",[],bars)
            self.assertEqual(weeks["2026-12-21"][0]["status"],"Invalidated")
            db=sqlite3.connect(root/"watchlist.sqlite")
            self.assertEqual(db.execute("SELECT count(*) FROM setups").fetchone()[0],1)
            db.close()

    def test_untriggered_setup_expires_next_week(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            row=dict(symbol="ABC",strategy="Trend pullback",score=50,
                     trigger=12,invalidation=8,status="Watching",reasons=["Test"])
            watchlist(root,"2026-12-21",[row],{})
            weeks=watchlist(root,"2026-12-28",[],{})
            self.assertEqual(weeks["2026-12-21"][0]["status"],"Expired")


if __name__=="__main__":
    unittest.main()


import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from weekly_discovery import classify, update


class WeeklyTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(sym="TEST", close=100, turnover_cr=2, dist_hi52=-1,
                        vol_mult=2, rs_1m=4, rsi=60, above_sma50=True,
                        above_sma200=True, cagr_3y_pct=15)

    def test_signals(self):
        signals = classify(self.row)
        self.assertEqual(len(signals["swing"]), 2)
        self.assertEqual(len(signals["invest"]), 1)
        self.assertFalse(any(classify(dict(self.row, turnover_cr=0.1)).values()))
        self.assertFalse(any(classify(dict(self.row, close=None)).values()))

    def test_week_union_and_reset(self):
        state = update({}, [self.row], "2026-12-21")
        update(state, [dict(self.row, sym="OTHER")], "2026-12-22")
        update(state, [self.row], "2026-12-22")
        update(state, [self.row], "2026-12-28")
        week = state["weeks"]["2026-12-21"]["swing"]
        self.assertEqual(set(week), {"TEST", "OTHER"})
        self.assertEqual(week["TEST"]["first_seen"], "2026-12-21")
        self.assertEqual(len(week["TEST"]["events"]), 2)
        self.assertEqual(set(state["weeks"]["2026-12-28"]["swing"]), {"TEST"})

    def test_missing_metrics(self):
        self.assertFalse(any(classify(dict(close=100, turnover_cr=10)).values()))
        self.assertFalse(any(classify(dict(self.row, close=float("nan"))).values()))


if __name__ == "__main__":
    unittest.main()

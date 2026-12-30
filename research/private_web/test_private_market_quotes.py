import datetime as dt
import unittest
from collect_private_market_quotes import valid_quote


class QuoteTests(unittest.TestCase):
    def test_same_session_valid(self):
        row=dict(exchTradeTime="28-Dec-2026 15:25:00",open=100,high=105,
                 low=98,ltp=103,tradeVolume=1000,opnInterest=20)
        quote=valid_quote(row,dt.date(2026,12,28))
        self.assertEqual(quote["ltp"],103)
        self.assertEqual(quote["oi"],20)
        self.assertIn("+05:30",quote["trade_time"])

    def test_stale_or_invalid_rejected(self):
        row=dict(exchTradeTime="27-Dec-2026 15:25:00",open=100,high=105,
                 low=98,ltp=103,tradeVolume=1000)
        self.assertIsNone(valid_quote(row,dt.date(2026,12,28)))
        row["exchTradeTime"]="28-Dec-2026 15:25:00"
        row["ltp"]=120
        self.assertIsNone(valid_quote(row,dt.date(2026,12,28)))


if __name__=="__main__":
    unittest.main()

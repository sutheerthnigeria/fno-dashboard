import io
import os
import unittest
import zipfile
from unittest.mock import patch

from exchange import compare, crosscheck
from smoke import HEADER, NSE, BSE, DAY, sample


class ExchangeTests(unittest.TestCase):
    def test_by_isin(self):
        pair, = sample()
        self.assertEqual((pair["symbol"],pair["bse"],pair["share"],pair["spread"]),("DEMO","OTHER",10,1))

    def test_invalid_pairs(self):
        for row in [BSE+BSE,BSE.replace("24,","23,"),BSE.replace("BSE","NSE"),
                    BSE.replace("01001","01002"),BSE.replace(",100\n",",0\n")]:
            self.assertRaises(ValueError,compare,DAY,(HEADER+NSE).encode(),(HEADER+row).encode())

    @patch.dict(os.environ,{"EXCHANGE_BASE":"https://mirror.example","EXCHANGE_TOKEN":"fake"})
    def test_zip_and_outage(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("bse.csv",HEADER+BSE)
        with patch("exchange.get",side_effect=[(HEADER+NSE).encode(),buf.getvalue()]) as get:
            self.assertEqual(crosscheck(DAY,[]),sample())
            self.assertIn("BSE_CM_0_0_0_20261224",get.call_args.args[0])
        warnings = []
        with patch("exchange.get",side_effect=TimeoutError):
            self.assertEqual(crosscheck(DAY,warnings),[])
            self.assertTrue(warnings)

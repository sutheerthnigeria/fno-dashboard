import unittest
from symbol_history import parse, suggest


class SymbolTests(unittest.TestCase):
    def test_chain_and_effective_date(self):
        changes = [("A","B","2010-01-01"),("B","C","2020-01-01")]
        self.assertEqual(suggest("C","2005-01-01","2026-01-01",changes)["symbol"],"A")
        self.assertEqual(suggest("C","2020-01-01","2026-01-01",changes)["symbol"],"C")

    def test_conflicting_sources(self):
        changes = [("A","C","2020-01-01"),("B","C","2020-01-01")]
        self.assertEqual(suggest("C","2000-01-01","2026-01-01",changes)["status"],"ambiguous")

    def test_bad_rows(self):
        changes, rejected = parse(b"Name,Old Symbol,New Symbol,Date of change\nX,A,B,01-Jan-2020\nY,,,bad\n")
        self.assertEqual(changes,[("A","B","2020-01-01")])
        self.assertEqual(rejected,1)


if __name__ == "__main__":
    unittest.main()

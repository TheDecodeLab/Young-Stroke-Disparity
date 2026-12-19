"""Synthetic-only tests of the no-Word-input display fingerprint workflow."""
import unittest
from scripts import reproduce_v128_from_frozen as r


class FrozenFigureTests(unittest.TestCase):
    def test_normalization_and_row_order(self):
        a=[["A","1,500 (+3.50)","−0.00 (−1.20, +2.30)"],
           ["B","Withheld","2.12 (CI withheld)"]]
        b=[["B","Withheld","+2.12 (CI withheld)"],
           ["A","1500 (3.5)","0.00 (-1.2, 2.3)"]]
        self.assertEqual(r.fingerprint(a,1),r.fingerprint(b,1))
        b[0][-1]="+2.13 (CI withheld)"
        self.assertNotEqual(r.fingerprint(a,1),r.fingerprint(b,1))

    def test_proxy_and_estimate(self):
        rows=[["sample",r.estimate({"estimate":1.234,"ci_low":-1.02,"ci_high":2.10})]]
        self.assertEqual(r.fig.table(r.proxy((["X","Y"],rows)),["X","Y"]),rows)
        self.assertEqual(r.estimate(None),"Withheld")
        self.assertEqual(r.estimate({"estimate":1.23}),"+1.23 (CI withheld)")
        with self.assertRaises(r.audit.CheckError):
            r.estimate({"estimate":1.0,"ci_low":2.0,"ci_high":3.0})

if __name__=="__main__":
    unittest.main()

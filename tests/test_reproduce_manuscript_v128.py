"""Fabricated values only. No real study artifact is required."""
import math
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from docx import Document
from scripts import reproduce_manuscript_v128 as r


class ReproductionTests(unittest.TestCase):
    def test_display_precision_and_withheld(self):
        r.check_triplet((1.2349,-0.3349,2.3451),"+1.23 (-0.33, +2.35)","test")
        r.check_triplet((1.23,None,None),"+1.23 (CI withheld)","test")
        with self.assertRaises(r.CheckError):
            r.check_triplet((1.25,None,None),"+1.23 (CI withheld)","test")
        with self.assertRaises(r.CheckError):
            r.check_triplet((1.23,0,2),"+1.23 (CI withheld)","test")
        with self.assertRaises(r.CheckError):
            r.equal_display(float("nan"),1,"test")


    def test_capture_reconciliation(self):
        m=Document()
        t=m.add_table(rows=1,cols=4)
        for c,v in zip(t.rows[0].cells,("Search rule","Overall n/N (%)",
                                        "95% Wilson CI (%)","Gain vs index only")):
            c.text=v
        n,counts=1000,[100,250,150,300]
        for i,k in enumerate(counts,1):
            z=1.959963984540054
            p=k/n
            d=1+z*z/n
            center=(p+z*z/(2*n))/d
            half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
            row=(f"Rule {i}: fabricated",f"{k}/{n:,} ({100*p:.2f})",
                 f"{100*(center-half):.2f}–{100*(center+half):.2f}",
                 "Reference" if i==1 else f"+{k-counts[0]} (+{100*(k-counts[0])/n:.2f} pp)")
            for c,v in zip(t.add_row().cells,row): c.text=v
        obj={"68":{"patient_cohort_aggregates":{"COHORT|uniform_18_50":
             {"n":n,"imp":100,"new_day0_other":150,"new_ed":50,"new_ed_or_pre2_day0":200}}},
             "91":{"analysis":{"quality":{"n":n,"counts":dict(zip(
                  (f"rule{i}" for i in range(1,5)),counts))}}}}
        r.check_capture(m,obj)
        obj["91"]["analysis"]["quality"]["counts"]["rule2"]+=1
        with self.assertRaisesRegex(r.CheckError,"Step68/91"):
            r.check_capture(m,obj)


    def test_private_path(self):
        with tempfile.TemporaryDirectory() as d:
            tmp_path=Path(d)
            private=tmp_path/"private"
            private.mkdir()
            with patch.object(r,"PRIVATE",private):
                r.safe_path(private/"new")
                with self.assertRaises(r.CheckError):
                    r.safe_path(tmp_path/"elsewhere")
                (private/"link").symlink_to(tmp_path,target_is_directory=True)
                with self.assertRaises(r.CheckError):
                    r.safe_path(private/"link"/"new")


if __name__=="__main__":
    unittest.main()

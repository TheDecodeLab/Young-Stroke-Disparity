"""Synthetic-only extraction checks; no clinical source data."""
from contextlib import closing
from datetime import date
from io import BytesIO
from zipfile import ZipFile
import sqlite3
import pytest
from scripts import step101c_final_procedure_extraction as s101c
from scripts import step68_joint_imaging_window_scan as s68
from scripts import step62_checkpointed_cohort as s62


def test_boundary_and_deduplication():
    s101c.self_test()


def test_exact_frozen_mask_reconciliation():
    with closing(sqlite3.connect(":memory:")) as db, closing(sqlite3.connect(":memory:")) as main:
        db.executescript(s101c.SCHEMA)
        main.executescript("""
        ATTACH DATABASE ':memory:' AS capture;
        CREATE TABLE capture.flags(cohort,patient,modality,mask);
        INSERT INTO capture.flags VALUES('primary','p','CT_HEAD',1);
        """)
        db.execute("INSERT INTO cpt VALUES('p','CT_HEAD',1)")
        db.executemany("INSERT INTO earliest VALUES('p','CPT_brain',?,'20200101')",
                       [(1,),(2,),(3,),(4,)])
        assert s101c.reconcile(db,main,"primary",s68)
        db.execute("UPDATE cpt SET mask=2")
        with pytest.raises(ValueError,match="masks fail"):
            s101c.reconcile(db,main,"primary",s68)


def test_completed_scan_no_reread():
    header=["patient_id","encounter_id","code_system","code","date"]
    prior={"relevant_manifest_counts":{"procedure.csv":{"row_count":3}},
           "files":{"procedure.csv":{"headers":header}}}
    ep={"imp":"i","start":"20200101","end":"20200102","date":date(2020,1,1),
        "ed":None,"ed_f":False,"recorded_end":True}
    subjects={"p":ep}
    book={("ICD-10-PCS","B020ZZZ"):("PCS_brain_core","20151001","20250930")}
    raw=BytesIO()
    with ZipFile(raw,"w") as z:
        z.writestr("procedure.csv",",".join(header)+"\np,i,CPT,70450,20200102\np,i,ICD-10-PCS,B020ZZZ,20200101\np,i,CPT,70450,20200101\n")
    with ZipFile(raw) as z, closing(sqlite3.connect(":memory:")) as db:
        db.executescript(s101c.SCHEMA)
        assert s101c.scan(db,z,z.getinfo("procedure.csv"),prior,subjects,book,s62,s68,2)==3
        assert s62.progress(db,"procedure")== (3,1)
        assert db.execute("SELECT day FROM earliest WHERE role='CPT_brain' AND rule=1").fetchone()==("20200101",)
        assert s101c.scan(db,None,None,prior,subjects,book,s62,s68,2)==3

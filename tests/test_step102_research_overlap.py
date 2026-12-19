from contextlib import closing
from itertools import product
from types import SimpleNamespace
import sqlite3

import numpy as np
import pandas as pd
import pytest

from scripts import step102_research_overlap as study


def synthetic():
    rng = np.random.default_rng(44)
    fields = study.s88.COMPARISONS
    x = pd.DataFrame(product(*(f[1:] for f in fields), ["2018","2019"],
                             ["25TO34","35TO44"], [0,1]),
                     columns=[f[0] for f in fields]+["year","age_band","held"])
    x["P"] = 1
    joint = np.zeros((len(x),16), dtype=int)
    joint[:,[0,10,15]] = rng.integers(25,80,size=(len(x),3))
    return x,joint


def test_filter_and_pair():
    x,j = synthetic()
    x.loc[0,"P"] = 0
    x.loc[1,"year"] = "2020"
    a,b = study.subset(x,j)
    assert np.array_equal(b,j[2:])
    out = study.paired(a,b,19,7)
    assert out["status"] == "ok"
    assert len(out["contrasts_pp"]) == 3
    for row in out["contrasts_pp"].values():
        change = row["rule2_minus_rule1"]
        assert change["estimate"] == pytest.approx(row["rule2"]["estimate"]-row["rule1"]["estimate"])
        assert change["ci95"][0] <= change["ci95"][1]


def test_unstable_resamples(monkeypatch):
    x,j = synthetic()
    fit = study.base.fit
    def observed_only(data, counts):
        if counts is not j:
            raise ValueError("synthetic failure")
        return fit(data,counts)
    monkeypatch.setattr(study.base,"fit",observed_only)
    out = study.paired(x,j,19,1)
    assert out["status"] == "insufficient_valid_bootstraps"
    assert "ci95" not in out["contrasts_pp"]["race"]["rule1"]


def test_temporal_and_encounter_windows():
    bits = SimpleNamespace(IMP=1,ED=2,NONIMP_PRE2=8,NONIMP_DAY0=16,
                           ANY_DAY0=128,ANY_PRE2=64,ANY_POST2=256)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            ATTACH DATABASE ':memory:' AS capture;
            CREATE TABLE idx(patient,cohort,start,principal);
            CREATE TABLE capture.flags(patient,cohort,mask);
        """)
        for i in range(80):
            db.execute("INSERT INTO idx VALUES (?, 'a','20190101',1)",(i,))
            for m in ([1,128+16] if i<12 else [1] if i<25 else [128+16] if i<40
                      else [256] if i<54 else []):
                db.execute("INSERT INTO capture.flags VALUES (?, 'a',?)",(i,m))
        db.executescript("INSERT INTO idx VALUES (80,'a','20170101',1),(81,'a','20180101',0);")
        j = np.zeros((1,16),dtype=int)
        j[0,[15,10,0]] = [25,15,40]
        result = study.windows(db,"a",bits,j)
        assert [r["n_with_code"] for r in result.values()] == [25,40,27,41]
        with pytest.raises(ValueError,match="disagree"):
            study.windows(db,"a",bits,j+1)

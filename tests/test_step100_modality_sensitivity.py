"""Fabricated-only tests for modality sensitivity."""
from types import SimpleNamespace
import numpy as np
import pytest
from scripts import step100_modality_sensitivity as s100


def test_modality_joint_bootstrap():
    s100.self_test()


def test_union_is_not_sum():
    cells=np.array([[0,15,15,8],[0,10,0,5],[0,0,15,3],[0,0,0,20]])
    out=s100.marginals(cells,cells[:,3],1)
    totals={k:v.sum(axis=0)@s100.s91.STATES for k,v in out.items()}
    assert list(totals["any"])==[11,16,11,16]
    assert totals["brain"][0]+totals["vascular"][0]==19


def test_unknown_modality_fails():
    bits=SimpleNamespace(IMP=1,ED=2,NONIMP_DAY0=16,NONIMP_PRE2=8)
    with pytest.raises(ValueError,match="Unclassified modality"):
        s100.modality_states({"unexpected":1},bits)

"""Fabricated-only Step101D tests."""
from scripts import step101d_final_analysis as s101


def test_synthetic_paired_models():
    s101.self_test()


def test_index_pcs_augmentation_and_earliest_date():
    d={("CPT_brain",2):"20200104",("PCS_brain_core",1):"20200103",
       ("PCS_head_region_sensitivity",1):"20200102",
       ("PCS_arterial_sensitivity",1):"20200101"}
    r1=s101.endpoints(d,1)
    r2=s101.endpoints(d,2)
    assert r1[0] is None and r2[0]=="20200104"
    assert r1[1]==r2[1]=="20200103"
    assert r1[2]==r2[2]=="20200102"
    assert r1[4]==r2[4]=="20200101"


def test_suppression():
    assert s101.safe_rate(5,100)=={"status":"withheld_small_cell"}
    assert s101.safe_partition([100,40,5,30],("a","b","c","d"))=={"status":"withheld_small_cell"}


def test_overlap_categories():
    assert [s101.partition(a,b) for a,b in [(False,False),(True,False),(False,True),(True,True)]]==[0,1,2,3]

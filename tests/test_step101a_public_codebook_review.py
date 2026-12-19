"""Public-only fabricated catalog and review tests."""
from scripts import step101a_public_codebook_review as s101


def test_pending_review_gate():
    s101.self_test()


def test_catalog_not_selected_by_observed_source():
    rows=s101.catalog_rows({2016:{"B020ZZZ":"CT of Brain","B32A0ZZ":"CT of Arm","B030ZZZ":"MR of Brain"}})
    assert len(rows)==4
    assert any(r["code"]=="B32A0ZZ" for r in rows)
    assert all(r["decision"]=="PENDING" for r in s101.pending(rows))

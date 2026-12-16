"""Synthetic-only Step101B tests; no downloads or clinical data."""
from io import BytesIO
from zipfile import ZipFile
import pytest
from scripts import step101b_verify_public_releases as s101


def test_scope_and_dates():
    s101.self_test()


def test_nonactive_cpt_rejected():
    b=BytesIO()
    with ZipFile(b,"w") as z:
        z.writestr("PPRRVUtest.csv","HCPCS,MOD,DESCRIPTION,STATUS\n61645,,test,D\n")
    with pytest.raises(ValueError,match="active status"):
        s101.cpt_active(b.getvalue())


def test_missing_exact_code_rejected():
    with pytest.raises(ValueError,match="membership mismatch"):
        s101.checked_titles({},2019)

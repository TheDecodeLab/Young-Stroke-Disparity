"""Synthetic checks for the crude paired-capture analysis."""
import numpy as np
import pytest
from scripts import step97_crude_demographic_capture as s97


def test_synthetic_crude_analysis():
    s97.self_test()


def test_paired_gain_identity_for_distinct_group_sizes():
    counts = np.array([[60, 30, 10], [90, 60, 50]])
    rates, rd = s97.differences(counts)
    np.testing.assert_allclose(rates, [[10, 40, 30], [25, 55, 30]])
    np.testing.assert_allclose(rd, [15, 15, 0])


def test_empty_group_rejected():
    with pytest.raises(ValueError, match="Empty comparison group"):
        s97.differences(np.array([[0, 0, 0], [20, 20, 20]]))

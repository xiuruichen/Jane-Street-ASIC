"""Blind round: I2C byte master, the published judge of the PCA9571 port expander on sw/firmware/i2c_frame.pasm
(docs/process/blind-round)."""
from blind_judges import check_blind


def test_pca9571_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "pca9571", {"i2c.pasm": "i2c_frame.pasm"}, clocks=65198)

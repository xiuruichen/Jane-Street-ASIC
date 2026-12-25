"""Blind round: SPI mode 0 frame engine, the published judges of MRF24J40 and RFM12 on the same program,
sw/firmware/spi_frame.pasm (docs/process/blind-round). The two submissions published identical programs."""
from blind_judges import check_blind


def test_mrf24j40_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "mrf24j40", {"spi.pasm": "spi_frame.pasm"}, clocks=52818)


def test_rfm12_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "rfm12", {"spi.pasm": "spi_frame.pasm"}, clocks=49906)

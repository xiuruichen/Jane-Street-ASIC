"""Blind round: ST7735 display write, the published judge on sw/firmware/st7735_write.pasm (docs/process/blind-round).
Slow: about 7.2 M model clocks."""
import pytest

from blind_judges import check_blind


@pytest.mark.slow
def test_st7735_blind_judge(request, tmp_path):
    check_blind(request, tmp_path, "st7735", {"st7735.pasm": "st7735_write.pasm"}, clocks=7226940)
